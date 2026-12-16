"""Comments and generic operation execution over registered business handlers."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import click

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.application import ZentaoApplication
from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import parse_json_object
from zentao_cli.modules.bugs.mutation_models import CommentPlan
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute, execute_local


def register_mutations(system: click.Group, bugs: click.Group, ops: click.Group) -> None:
    @bugs.command("comment")
    @click.argument("bug_id", type=click.IntRange(min=1))
    @click.option("--inspect", "inspect_mode", is_flag=True)
    @click.option("--plan", "plan_mode", is_flag=True, help="Preview a plan (default).")
    @click.option("--execute", "execute_mode", is_flag=True)
    @click.option("--body")
    @click.option("--edit-action", type=click.IntRange(min=1))
    @click.option("--body-file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option(
        "--attachment", multiple=True, type=click.Path(exists=True, dir_okay=False, path_type=Path)
    )
    @click.option("--plan-file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option("--plan-out", type=click.Path(dir_okay=False, path_type=Path))
    @click.pass_obj
    def comment(
        context: AppContext,
        bug_id: int,
        inspect_mode: bool,
        plan_mode: bool,
        execute_mode: bool,
        body: str | None,
        edit_action: int | None,
        body_file: Path | None,
        attachment: tuple[Path, ...],
        plan_file: Path | None,
        plan_out: Path | None,
    ) -> None:
        """Plan or execute a comment, preserving all Bug business fields."""
        if sum((inspect_mode, plan_mode, execute_mode)) > 1:
            raise click.UsageError("inspect、plan、execute 不能混用")
        if inspect_mode and any(
            (body is not None, body_file, attachment, plan_file, plan_out, edit_action)
        ):
            raise click.UsageError("inspect 不接受写入参数")
        if plan_file and any((body is not None, body_file, attachment, edit_action)):
            raise click.UsageError("plan-file 不能与正文或附件参数混用")
        if (
            not inspect_mode
            and not plan_file
            and (int(body is not None) + int(body_file is not None) != 1)
        ):
            raise click.UsageError("必须且只能选择 body 或 body-file")
        if plan_out and plan_out.exists():
            raise click.UsageError("计划输出文件已存在，请使用新路径")

        async def run(app: ZentaoApplication) -> OperationResult:
            if inspect_mode:
                return await app.bug_ops.comment.inspect(bug_id)
            if plan_file:
                typed = CommentPlan.model_validate_json(plan_file.read_text(encoding="utf-8-sig"))
                if typed.bug_id != bug_id:
                    raise click.UsageError("计划目标与命令目标不一致")
                plan = parse_json_object(typed.model_dump(mode="json"))
            else:
                value = body_file.read_text(encoding="utf-8-sig") if body_file else body or ""
                plan = await app.bug_ops.comment.plan_document(
                    bug_id, value, attachment, edit_action=edit_action
                )
            if plan_out:
                write_json_atomic(plan_out, plan)
            if execute_mode:
                return await app.ops.apply(plan)
            return {"plan": plan, "output": str(plan_out.resolve()) if plan_out else None}

        execute(context, "qa.bug.comment", run)

    @system.group("capability")
    def capabilities() -> None:
        """Discover implemented operations; server permissions require object inspection."""

    @capabilities.command("list")
    @click.pass_obj
    def list_capabilities(context: AppContext) -> None:
        from zentao_cli.bootstrap.capabilities import capability_catalog

        execute_local(
            context,
            "system.capability.list",
            lambda: [item.model_dump(mode="json") for item in capability_catalog()],
        )

    @capabilities.command("show")
    @click.argument("operation")
    @click.pass_obj
    def show_capability(context: AppContext, operation: str) -> None:
        from zentao_cli.bootstrap.capabilities import capability_catalog

        def run() -> OperationResult:
            for item in capability_catalog():
                if item.operation == operation:
                    return item.model_dump(mode="json")
            raise CommandError(ErrorCode.CAPABILITY_UNAVAILABLE, "未注册的操作名称")

        execute_local(context, "system.capability.show", run)

    @ops.command("apply")
    @click.option(
        "--plan-file", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path)
    )
    @click.pass_obj
    def apply_operation(context: AppContext, plan_file: Path) -> None:
        async def run(app: ZentaoApplication) -> OperationResult:
            plan = parse_json_object(json.loads(plan_file.read_text(encoding="utf-8-sig")))
            if not isinstance(plan, dict):
                raise CommandError(ErrorCode.INVALID_PLAN, "计划必须为 JSON 对象")
            return await app.ops.apply(plan)

        execute(context, "ops.apply", run)

    @ops.command("show")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def show_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.show", lambda app: app.ops.show(str(operation_id)))

    @ops.command("verify")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def verify_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.verify", lambda app: app.ops.verify(str(operation_id)))

    @ops.command("resume")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def resume_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.resume", lambda app: app.ops.resume(str(operation_id)))
