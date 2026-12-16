"""File download, raw read, and explicit REPL commands."""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import click

from zentao_cli import __version__
from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.application import ZentaoApplication
from zentao_cli.application.raw import RawView
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.domain.limits import RAW_MAX_BYTES
from zentao_cli.utils.repl_skin import ReplSkin

from .context import AppContext
from .execution import execute


def register_resources(system: click.Group, debug: click.Group, root: click.Group) -> None:
    @system.group("file")
    def files_group() -> None:
        """Download authenticated files."""

    @files_group.command("download")
    @click.argument("file_id", type=click.IntRange(min=1))
    @click.argument("extension")
    @click.option("--output", type=click.Path(path_type=Path), required=True)
    @click.option("--overwrite", is_flag=True)
    @click.pass_obj
    def files_download(
        context: AppContext,
        file_id: int,
        extension: str,
        output: Path,
        overwrite: bool,
    ) -> None:
        target = output.expanduser().resolve()
        if target.exists() and not overwrite:
            raise click.UsageError(f"输出文件已存在：{target}；请显式传 --overwrite")

        async def operation(application: ZentaoApplication) -> JsonObject:
            result = await application.files.download(file_id, extension, target)
            return parse_json_object(result.model_dump(mode="json"))

        execute(
            context,
            "system.file.download",
            operation,
        )

    @debug.group("raw")
    def raw_group() -> None:
        """Use the restricted authenticated GET escape hatch."""

    @raw_group.command("get")
    @click.argument("path")
    @click.option("--param", "params", multiple=True)
    @click.option("--view", type=click.Choice(["summary", "full"]))
    @click.option("--select", "pointers", multiple=True)
    @click.option("--max-bytes", type=click.IntRange(min=1), default=RAW_MAX_BYTES)
    @click.option("--output", type=click.Path(path_type=Path))
    @click.option("--overwrite", is_flag=True)
    @click.pass_obj
    def raw_get(
        context: AppContext,
        path: str,
        params: tuple[str, ...],
        view: str | None,
        pointers: tuple[str, ...],
        max_bytes: int,
        output: Path | None,
        overwrite: bool,
    ) -> None:
        parsed: dict[str, str] = {}
        for item in params:
            if "=" not in item:
                raise click.UsageError(f"无效 --param {item!r}；必须是 KEY=VALUE")
            key, value = item.split("=", 1)
            parsed[key] = value
        effective_view: RawView = (
            "full" if view == "full" or (view is None and output) else "summary"
        )

        async def operation(application: ZentaoApplication) -> JsonObject:
            result = await application.raw.get(
                path,
                parsed,
                view=effective_view,
                pointers=pointers,
                max_bytes=None if output else max_bytes,
            )
            if output is None:
                return parse_json_object(result.model_dump(mode="json"))
            target = output.expanduser().resolve()
            size = write_json_atomic(
                target,
                {
                    "schema": "zentao-cli.raw/v1",
                    "source": path,
                    "data": result.vendor,
                },
                overwrite=overwrite,
            )
            return {
                "output": str(target),
                "bytes": size,
                "view": effective_view,
                "selected": list(pointers),
            }

        execute(context, "debug.raw.get", operation)

    @debug.command("repl")
    @click.pass_obj
    def repl(context: AppContext) -> None:
        """Start an explicit interactive shell for human exploration."""
        if not sys.stdin.isatty():
            raise click.UsageError("REPL 需要交互式终端")
        skin = ReplSkin("zentao", __version__)
        skin.print_banner()
        session = skin.create_prompt_session()
        prefix = ["--profile", context.profile.name]
        while True:
            try:
                line = skin.get_input(session, context=context.profile.name)
            except (EOFError, KeyboardInterrupt):
                break
            if line in {"quit", "exit"}:
                break
            if not line:
                continue
            try:
                root.main(args=[*prefix, *shlex.split(line)], standalone_mode=False)
            except click.ClickException as error:
                skin.error(error.format_message())
            except click.exceptions.Exit:
                pass
        skin.print_goodbye()


__all__ = ["register_resources"]
