"""Task, effort and daily command adapters. Writes create plans by default."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, ParamSpec, TypeVar

import click

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.efforts.models import EffortInput
from zentao_cli.modules.tasks.limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT
from zentao_cli.modules.tasks.models import TaskEdit
from zentao_cli.platform.operations.models import OperationResult
from zentao_cli.presentation.context import AppContext
from zentao_cli.presentation.execution import execute
from zentao_cli.workflows.daily.models import ExportFormat

if TYPE_CHECKING:
    from zentao_cli.application.facade import ZentaoApplication

P = ParamSpec("P")
R = TypeVar("R")


async def finish_plan(
    app: ZentaoApplication, plan: JsonObject, output: Path | None, execute_now: bool
) -> OperationResult:
    if output:
        write_json_atomic(output, plan, overwrite=False)
    return await app.ops.apply(plan) if execute_now else plan


def register_work(project_group: click.Group, work_group: click.Group) -> None:
    @project_group.group("task")
    def task_group() -> None:
        """Inspect and edit tasks."""

    @task_group.command("list")
    @click.option("--project-id", type=click.IntRange(min=1))
    @click.option("--assigned-to", default="me", help="Account, me, or all")
    @click.option(
        "--limit", type=click.IntRange(1, MAX_TASKS_PER_PROJECT), default=DEFAULT_TASK_LIMIT
    )
    @click.pass_obj
    def task_list(
        context: AppContext, project_id: int | None, limit: int, assigned_to: str
    ) -> None:
        execute(
            context,
            "project.task.list",
            lambda app: app.tasks.list(
                project_id, limit, None if assigned_to == "all" else assigned_to
            ),
        )

    @task_group.command("show")
    @click.argument("task_id", type=click.IntRange(min=1))
    @click.pass_obj
    def task_show(context: AppContext, task_id: int) -> None:
        execute(context, "project.task.show", lambda app: app.tasks.show(task_id))

    @task_group.command("inspect")
    @click.argument("task_id", type=click.IntRange(min=1))
    @click.pass_obj
    def task_inspect(context: AppContext, task_id: int) -> None:
        execute(context, "project.task.inspect", lambda app: app.tasks.inspect(task_id))

    @task_group.command("edit")
    @click.argument("task_id", type=click.IntRange(min=1))
    @click.option("--name")
    @click.option("--assigned-to")
    @click.option("--remaining", help="Explicit remaining-hour estimate")
    @click.option(
        "--description-file", type=click.Path(path_type=Path, exists=True, dir_okay=False)
    )
    @click.option("--plan-out", "output", type=click.Path(path_type=Path))
    @click.option("--execute", "execute_now", is_flag=True)
    @click.pass_obj
    def task_edit(
        context: AppContext,
        task_id: int,
        name: str | None,
        assigned_to: str | None,
        remaining: str | None,
        output: Path | None,
        execute_now: bool,
        description_file: Path | None,
    ) -> None:
        async def run(app: ZentaoApplication) -> OperationResult:
            value = TaskEdit.model_validate(
                {
                    "name": name,
                    "assigned_to": assigned_to,
                    "remaining": remaining,
                    "description": description_file.read_text(encoding="utf-8")
                    if description_file
                    else None,
                }
            )
            return await finish_plan(app, await app.tasks.plan(task_id, value), output, execute_now)

        execute(context, "project.task.edit", run)

    @work_group.group("effort")
    def effort_group() -> None:
        """Read and record task effort (Legacy task estimates)."""

    @effort_group.command("list")
    @click.option("--task-id", type=click.IntRange(min=1), required=True)
    @click.option("--account")
    @click.option("--date", "work_date", type=click.DateTime(formats=["%Y-%m-%d"]))
    @click.pass_obj
    def effort_list(
        context: AppContext, task_id: int, account: str | None, work_date: datetime | None
    ) -> None:
        execute(
            context,
            "work.effort.list",
            lambda app: app.efforts.list_efforts(
                task_id, account, work_date.date() if work_date else None
            ),
        )

    def effort_options(function: Callable[P, R]) -> Callable[P, R]:
        for decorator in (
            click.option("--task-id", type=click.IntRange(min=1), required=True),
            click.option(
                "--date", "work_date", type=click.DateTime(formats=["%Y-%m-%d"]), required=True
            ),
            click.option("--hours", required=True),
            click.option("--remaining", required=True),
            click.option("--content", "work", required=True),
            click.option("--plan-out", "output", type=click.Path(path_type=Path)),
            click.option("--execute", "execute_now", is_flag=True),
        ):
            function = decorator(function)
        return function

    def effort_command(
        context: AppContext,
        task_id: int,
        work_date: datetime,
        hours: str,
        remaining: str,
        work: str,
        output: Path | None,
        execute_now: bool,
        effort_id: int | None = None,
    ) -> None:
        async def run(app: ZentaoApplication) -> OperationResult:
            value = EffortInput.model_validate(
                {
                    "work_date": work_date.date(),
                    "hours": hours,
                    "remaining": remaining,
                    "work": work,
                }
            )
            service = app.effort_edits if effort_id is not None else app.efforts
            plan = await service.plan_effort(task_id, value, effort_id)
            return await finish_plan(app, plan, output, execute_now)

        execute(context, "work.effort.edit" if effort_id else "work.effort.add", run)

    effort_group.command("add")(effort_options(click.pass_obj(effort_command)))

    @effort_group.command("edit")
    @click.argument("effort_id", type=click.IntRange(min=1))
    @effort_options
    @click.pass_obj
    def edit_own(
        context: AppContext,
        task_id: int,
        work_date: datetime,
        hours: str,
        remaining: str,
        work: str,
        output: Path | None,
        execute_now: bool,
        effort_id: int,
    ) -> None:
        effort_command(
            context, task_id, work_date, hours, remaining, work, output, execute_now, effort_id
        )

    @work_group.group("daily")
    def daily_group() -> None:
        """Aggregate exact work date/account across explicitly selected tasks."""

    def daily_options(function: Callable[P, R]) -> Callable[P, R]:
        for decorator in (
            click.option("--task-id", "task_ids", multiple=True, type=click.IntRange(min=1)),
            click.option("--project-id", "project_ids", multiple=True, type=click.IntRange(min=1)),
            click.option(
                "--date", "work_date", type=click.DateTime(formats=["%Y-%m-%d"]), required=True
            ),
            click.option("--account"),
        ):
            function = decorator(function)
        return function

    @daily_group.command("show")
    @daily_options
    @click.pass_obj
    def daily_show(
        context: AppContext,
        task_ids: tuple[int, ...],
        work_date: datetime,
        account: str | None,
        project_ids: tuple[int, ...],
    ) -> None:
        day: date = work_date.date()
        execute(
            context,
            "work.daily.show",
            lambda app: app.daily.show(task_ids, day, account, project_ids),
        )

    @daily_group.command("export")
    @click.option("--output", type=click.Path(path_type=Path), required=True)
    @click.option(
        "--format",
        "format_name",
        type=click.Choice([item.value for item in ExportFormat]),
        default=ExportFormat.MARKDOWN.value,
    )
    @daily_options
    @click.pass_obj
    def daily_export(
        context: AppContext,
        task_ids: tuple[int, ...],
        work_date: datetime,
        account: str | None,
        output: Path,
        project_ids: tuple[int, ...],
        format_name: str,
    ) -> None:
        day: date = work_date.date()
        execute(
            context,
            "work.daily.export",
            lambda app: app.daily.export(
                task_ids, day, account, output, project_ids, ExportFormat(format_name)
            ),
        )
