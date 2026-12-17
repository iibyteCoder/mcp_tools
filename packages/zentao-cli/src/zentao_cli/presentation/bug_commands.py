"""Bug query, evidence, and workflow command adapters."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import TextIO

import click

from zentao_cli.adapters.files import replace_with_retry
from zentao_cli.application import ZentaoApplication
from zentao_cli.composition import ApplicationRuntime
from zentao_cli.domain import CommandResult
from zentao_cli.domain.json import JsonObject
from zentao_cli.domain.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from zentao_cli.modules.bugs.models import BugQuery, BugScope, BugStatus
from zentao_cli.security import sanitize_external

from .context import AppContext
from .errors import map_error
from .execution import execute
from .output import emit_result


def register_bugs(root: click.Group) -> click.Group:
    @root.group("bug")
    def bugs_group() -> None:
        """List, inspect, export, and safely resolve bugs."""

    @bugs_group.command("list")
    @click.option(
        "--scope", type=click.Choice(["assigned", "project", "product"]), default="assigned"
    )
    @click.option("--project-id", multiple=True, type=click.IntRange(min=1))
    @click.option("--product-id", multiple=True, type=click.IntRange(min=1))
    @click.option(
        "--status", type=click.Choice(["all", "active", "resolved", "closed"]), default="all"
    )
    @click.option("--assigned-to")
    @click.option("--keywords")
    @click.option(
        "--page-size",
        type=click.IntRange(min=1, max=MAX_PAGE_SIZE),
        default=DEFAULT_PAGE_SIZE,
    )
    @click.option("--order-by", default="id_desc")
    @click.option("--limit", type=click.IntRange(min=1))
    @click.option(
        "--format",
        "output_format",
        type=click.Choice(["table", "json", "jsonl"]),
        default="table",
    )
    @click.option("--output", type=click.Path(path_type=Path))
    @click.pass_obj
    def bugs_list(
        context: AppContext,
        scope: str,
        project_id: tuple[int, ...],
        product_id: tuple[int, ...],
        status: str,
        assigned_to: str | None,
        keywords: str | None,
        page_size: int,
        order_by: str,
        limit: int | None,
        output_format: str,
        output: Path | None,
    ) -> None:
        query = _query(
            scope,
            project_id,
            product_id,
            status,
            assigned_to,
            keywords,
            page_size,
            order_by,
            limit,
        )
        if output is not None and output_format != "jsonl":
            raise click.UsageError("--output 只能与 --format jsonl 一起使用")
        if output_format == "jsonl":
            _stream_bugs(context, query, output)
            return
        if output_format == "json":
            context.json_mode = True

        async def operation(application: ZentaoApplication) -> JsonObject:
            result = await application.bugs.list(query)
            return result.model_dump(mode="json")

        execute(context, "qa.bug.list", operation)

    @bugs_group.command("show")
    @click.argument("bug_ids", nargs=-1, required=True, type=click.IntRange(min=1))
    @click.option(
        "--view",
        type=click.Choice(["overview", "description", "timeline", "metadata", "full", "raw"]),
        default="overview",
    )
    @click.pass_obj
    def bugs_show(context: AppContext, bug_ids: tuple[int, ...], view: str) -> None:
        execute(context, "qa.bug.show", lambda application: application.bugs.views(bug_ids, view))

    @bugs_group.command("export")
    @click.argument("bug_ids", nargs=-1, required=True, type=click.IntRange(min=1))
    @click.option("--output", type=click.Path(path_type=Path), default=Path(".zentao/bugs"))
    @click.option("--attachments", type=click.Choice(["all", "none"]), default="all")
    @click.option("--details", is_flag=True)
    @click.option("--overwrite", is_flag=True)
    @click.pass_obj
    def bugs_export(
        context: AppContext,
        bug_ids: tuple[int, ...],
        output: Path,
        attachments: str,
        details: bool,
        overwrite: bool,
    ) -> None:
        async def operation(application: ZentaoApplication) -> JsonObject:
            result = await application.bugs.export(
                bug_ids,
                output,
                attachments=attachments == "all",
                overwrite=overwrite,
                details=details,
            )
            # `details` is absent (not null) unless requested: the CLI shape has
            # always omitted the key, so the optional field is dropped here
            # instead of at the renderer.
            return result.model_dump(mode="json", exclude_none=True)

        execute(context, "qa.bug.export", operation)

    return bugs_group


def _query(
    scope: str,
    project_ids: tuple[int, ...],
    product_ids: tuple[int, ...],
    status: str,
    assigned_to: str | None,
    keywords: str | None,
    page_size: int,
    order_by: str,
    limit: int | None,
) -> BugQuery:
    if scope == "assigned" and (project_ids or product_ids):
        raise click.UsageError("assigned 范围不能指定 project-id 或 product-id")
    if scope == "project" and (not project_ids or product_ids):
        raise click.UsageError("project 范围必须只指定至少一个 --project-id")
    if scope == "product" and (not product_ids or project_ids):
        raise click.UsageError("product 范围必须只指定至少一个 --product-id")
    domain_scope = {
        "assigned": BugScope.MINE,
        "project": BugScope.PROJECT,
        "product": BugScope.PRODUCT,
    }[scope]
    return BugQuery(
        scope=domain_scope,
        project_ids=project_ids,
        product_ids=product_ids,
        statuses=(BugStatus(status),),
        assigned_to=assigned_to,
        keywords=keywords,
        page_size=page_size,
        order_by=order_by,
        limit=limit,
    )


def _stream_bugs(context: AppContext, query: BugQuery, output: Path | None) -> None:
    async def run() -> tuple[int, str | None, str]:
        target = output.expanduser().resolve() if output else None
        temporary = target.with_name(f".{target.name}.part") if target else None
        stream = None
        count = 0
        try:
            if temporary:
                temporary.parent.mkdir(parents=True, exist_ok=True)
                stream = temporary.open("w", encoding="utf-8", newline="\n")
            async with ApplicationRuntime(
                context.profile, concurrency=context.concurrency
            ) as application:
                backend = application.backend_name
                async for item in application.bugs.iter(query):
                    record = _stream_record(
                        "item",
                        sanitize_external(item),
                        context.profile.name,
                        backend,
                    )
                    _write_record(record, stream)
                    count += 1
                summary = _stream_record(
                    "summary",
                    {"returned": count, "output": str(target) if target else None},
                    context.profile.name,
                    backend,
                )
                _write_record(summary, stream)
            if stream:
                stream.close()
                stream = None
                assert temporary is not None and target is not None
                replace_with_retry(temporary, target)
            return count, str(target) if target else None, backend
        finally:
            if stream:
                stream.close()
            if temporary:
                temporary.unlink(missing_ok=True)

    try:
        count, target, backend = asyncio.run(run())
        if output:
            emit_result(
                CommandResult.success(
                    "qa.bug.list",
                    {"returned": count, "output": target},
                    profile=context.profile.name,
                    backend=backend,
                ),
                json_mode=True,
            )
    except Exception as error:
        mapped = map_error(error)
        record = _stream_record(
            "error", mapped.payload().model_dump(mode="json"), context.profile.name, None
        )
        click.echo(json.dumps(record, ensure_ascii=False))
        raise click.exceptions.Exit(mapped.exit_code) from error


def _stream_record(
    record_type: str,
    data: object,
    profile: str,
    backend: str | None,
) -> dict[str, object]:
    return {
        "schema": "zentao-cli.stream/v2",
        "type": record_type,
        "command": "qa.bug.list",
        "data": sanitize_external(data),
        "meta": {
            key: value for key, value in {"profile": profile, "backend": backend}.items() if value
        },
    }


def _write_record(record: dict[str, object], stream: TextIO | None) -> None:
    line = json.dumps(record, ensure_ascii=False)
    if stream:
        stream.write(line + "\n")
    else:
        click.echo(line)


__all__ = ["register_bugs"]
