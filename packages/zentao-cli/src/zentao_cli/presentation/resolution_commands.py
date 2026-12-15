"""Bug resolution plans use the same persisted execution path as other writes."""

from __future__ import annotations

from pathlib import Path

import click
from pydantic import ValidationError

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.application import ZentaoApplication
from zentao_cli.modules.bugs.resolution_models import Resolution, ResolveIntent, ResolveMode
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute


def register_resolution(bugs_group: click.Group) -> None:
    @bugs_group.command("resolve")
    @click.argument("bug_id", type=click.IntRange(min=1))
    @click.option("--inspect", "inspect_mode", is_flag=True)
    @click.option("--plan", "plan_mode", is_flag=True, help="Preview a plan (default).")
    @click.option("--execute", "execute_mode", is_flag=True)
    @click.option("--plan-out", type=click.Path(dir_okay=False, path_type=Path))
    @click.option("--resolution", type=click.Choice([item.value for item in Resolution]))
    @click.option("--build")
    @click.option("--duplicate-bug", type=click.IntRange(min=1))
    @click.option("--assigned-to", default="")
    @click.option("--comment", default="")
    @click.pass_obj
    def bugs_resolve(
        context: AppContext,
        bug_id: int,
        inspect_mode: bool,
        plan_mode: bool,
        execute_mode: bool,
        plan_out: Path | None,
        resolution: str | None,
        build: str | None,
        duplicate_bug: int | None,
        assigned_to: str,
        comment: str,
    ) -> None:
        """Freeze a resolution plan, or execute it with explicit --execute."""
        if sum((inspect_mode, plan_mode, execute_mode)) > 1:
            raise click.UsageError("inspect、plan、execute 不能混用")
        if inspect_mode and plan_out:
            raise click.UsageError("inspect 不接受 plan-out")
        if plan_out and plan_out.exists():
            raise click.UsageError("计划输出文件已存在，请使用新路径")
        try:
            intent = ResolveIntent(
                bug_id=bug_id,
                mode=ResolveMode.INSPECT if inspect_mode else ResolveMode.PLAN,
                resolution=Resolution(resolution) if resolution else None,
                build=build,
                duplicate_bug=duplicate_bug,
                assigned_to=assigned_to,
                comment=comment,
            )
        except ValidationError as error:
            raise click.UsageError(str(error)) from error

        async def run(app: ZentaoApplication) -> OperationResult:
            if inspect_mode:
                return await app.bug_ops.resolution.inspect(intent.bug_id)
            plan = await app.bug_ops.resolution.plan(intent)
            if plan_out:
                write_json_atomic(plan_out, plan)
            if execute_mode:
                return await app.ops.apply(plan)
            return {"plan": plan, "output": str(plan_out.resolve()) if plan_out else None}

        execute(context, "qa.bug.resolve", run)
