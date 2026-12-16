"""Bug assignment command adapter."""

from __future__ import annotations

from pathlib import Path

import click

from zentao_cli.application import ZentaoApplication
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute
from .plan_output import ensure_output_available, plan_response, write_plan


def register_assignment(bugs_group: click.Group) -> None:
    @bugs_group.command("assign")
    @click.argument("bug_id", type=click.IntRange(min=1))
    @click.option(
        "--assignee",
        required=True,
        help="稳定的禅道账号，不接受显示名称猜测。",
    )
    @click.option("--plan-out", type=click.Path(dir_okay=False, path_type=Path))
    @click.option("--execute", "execute_now", is_flag=True)
    @click.pass_obj
    def bug_assign(
        context: AppContext,
        bug_id: int,
        assignee: str,
        plan_out: Path | None,
        execute_now: bool,
    ) -> None:
        """Freeze a single-Bug assignment plan, or execute it explicitly."""
        ensure_output_available(plan_out)

        async def run(app: ZentaoApplication) -> OperationResult:
            plan = await app.bug_ops.assignment.plan(bug_id, assignee)
            output = write_plan(plan_out, plan)
            if execute_now:
                return await app.ops.apply(plan)
            return plan_response(plan, output)

        execute(context, "qa.bug.assign", run)


__all__ = ["register_assignment"]
