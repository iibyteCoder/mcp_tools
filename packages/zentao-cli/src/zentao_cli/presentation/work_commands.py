"""Task, effort and daily command adapters. Writes create plans by default."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, ParamSpec, TypeVar

import click

from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.efforts.models import EffortInput
from zentao_cli.modules.tasks.enums import TaskWriteAction
from zentao_cli.modules.tasks.limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT
from zentao_cli.modules.tasks.write_models import (
    DATE_FORMAT,
    MAX_PRIORITY,
    MIN_PRIORITY,
    ZERO_HOURS,
    TaskWritePatch,
)
from zentao_cli.modules.tasks.write_specs import FIELD_SPECS, FieldKind, FieldSpec, action_spec
from zentao_cli.platform.operations.models import OperationResult
from zentao_cli.presentation.context import AppContext
from zentao_cli.presentation.execution import execute
from zentao_cli.presentation.plan_output import (
    ensure_output_available,
    write_plan,
)
from zentao_cli.workflows.daily.models import ExportFormat

if TYPE_CHECKING:
    from zentao_cli.application.facade import ZentaoApplication

P = ParamSpec("P")
R = TypeVar("R")


async def finish_plan(
    app: ZentaoApplication, plan: JsonObject, output: Path | None, execute_now: bool
) -> OperationResult:
    write_plan(output, plan)
    return await app.ops.apply(plan) if execute_now else plan


def apply_field_option(spec: FieldSpec, function: Callable[P, R]) -> Callable[P, R]:
    """Declare one field option from its spec: name, value type and help text."""
    name = f"--{spec.field.option}"
    match spec.kind:
        case FieldKind.DATE:
            return click.option(
                name,
                spec.field.key,
                type=click.DateTime(formats=[DATE_FORMAT]),
                help=spec.help,
            )(function)
        case FieldKind.PRIORITY:
            return click.option(
                name,
                spec.field.key,
                type=click.IntRange(MIN_PRIORITY, MAX_PRIORITY),
                help=spec.help,
            )(function)
        case FieldKind.HOURS:
            return click.option(name, spec.field.key, metavar="HOURS", help=spec.help)(function)
        case FieldKind.FILE:
            return click.option(
                name,
                spec.field.key,
                type=click.Path(path_type=Path, exists=True, dir_okay=False),
                help=spec.help,
            )(function)
        case FieldKind.TEXT:
            return click.option(name, spec.field.key, help=spec.help)(function)


def field_options(action: TaskWriteAction) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Every option an action accepts, generated from the declared field table."""
    spec = action_spec(action)

    def decorate(function: Callable[P, R]) -> Callable[P, R]:
        for field_spec in FIELD_SPECS:
            if spec.allows(field_spec.field):
                function = apply_field_option(field_spec, function)
        return function

    return decorate


def patch_from_cli(values: Mapping[str, object]) -> TaskWritePatch:
    """Convert generated CLI values into the typed patch; file inputs become text."""
    data: dict[str, object] = {}
    for spec in FIELD_SPECS:
        value = values.get(spec.field.key)
        if value is None:
            continue
        match spec.kind:
            case FieldKind.FILE:
                data[spec.field.key] = Path(str(value)).read_text(encoding="utf-8")
            case FieldKind.DATE:
                data[spec.field.key] = value.date() if isinstance(value, datetime) else value
            case _:
                data[spec.field.key] = value
    return TaskWritePatch.model_validate(data)


def remark_value(comment: str | None, comment_file: Path | None) -> str | None:
    """Inline or file-based remark; both at once is ambiguous usage."""
    if comment_file is not None:
        if comment is not None:
            raise click.UsageError("--comment 与 --comment-file 只能提供一个")
        return comment_file.read_text(encoding="utf-8")
    return comment


def hours_value(text: str) -> Decimal:
    try:
        return Decimal(text)
    except InvalidOperation as error:
        raise click.BadParameter(f"无法解析工时：{text}", param_hint="--consumed-hours") from error


def register_work(project_group: click.Group, work_group: click.Group) -> None:
    @project_group.group("task")
    def task_group() -> None:
        """Inspect, edit and finish tasks."""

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
    @click.option("--comment", help="编辑动作备注（可只写备注，不改任何字段）")
    @click.option(
        "--comment-file",
        type=click.Path(path_type=Path, exists=True, dir_okay=False),
        help="从 UTF-8 文件读取编辑动作备注",
    )
    @field_options(TaskWriteAction.EDIT)
    @click.option("--plan-out", "output", type=click.Path(path_type=Path))
    @click.option("--execute", "execute_now", is_flag=True)
    @click.pass_obj
    def task_edit(
        context: AppContext,
        /,
        task_id: int,
        comment: str | None,
        comment_file: Path | None,
        output: Path | None,
        execute_now: bool,
        **fields: object,
    ) -> None:
        """Patch declared task fields and optionally record an edit remark.

        The comment belongs to the edit action itself; it is not a completion
        remark (use task finish for that). Without --execute only a plan is frozen:
        no write request is sent until `ops apply --plan-file` runs it.
        """
        ensure_output_available(output)
        patch = patch_from_cli(fields)
        remark = remark_value(comment, comment_file)

        async def run(app: ZentaoApplication) -> OperationResult:
            plan = await app.task_writes.plan(task_id, TaskWriteAction.EDIT, patch, remark)
            return await finish_plan(app, plan, output, execute_now)

        execute(context, "project.task.edit", run)

    @task_group.command("finish")
    @click.argument("task_id", type=click.IntRange(min=1))
    @click.option("--comment", help="完成备注（必填，与 --comment-file 二选一）")
    @click.option(
        "--comment-file",
        type=click.Path(path_type=Path, exists=True, dir_okay=False),
        help="从 UTF-8 文件读取完成备注（必填，与 --comment 二选一）",
    )
    @click.option(
        "--finished-date",
        type=click.DateTime(formats=[DATE_FORMAT]),
        help=f"完成日期，默认当天（{DATE_FORMAT}）",
    )
    @click.option(
        "--consumed-hours",
        metavar="HOURS",
        default=str(ZERO_HOURS),
        help=("本次新增工时；提交时 consumed=写前累计+HOURS（禅道只认求和后的 consumed），默认 0"),
    )
    @field_options(TaskWriteAction.FINISH)
    @click.option("--plan-out", "output", type=click.Path(path_type=Path))
    @click.option("--execute", "execute_now", is_flag=True)
    @click.pass_obj
    def task_finish(
        context: AppContext,
        /,
        task_id: int,
        comment: str | None,
        comment_file: Path | None,
        finished_date: datetime | None,
        consumed_hours: str,
        output: Path | None,
        execute_now: bool,
        **fields: object,
    ) -> None:
        """Mark a task finished with the completion remark (terminal action).

        `consumed` is the pre-write accumulated total plus this run's added hours
        (ZenTao 12.4.2 stores only the summed `consumed`), and finishing a task
        writes no work-hour record of its own — use `work effort add` for that.

        finish is terminal: the task becomes done and can only be reopened from
        ZenTao itself. Without --execute only a plan is frozen: no write request
        is sent until `ops apply --plan-file` runs it.
        """
        ensure_output_available(output)
        patch = patch_from_cli(fields)
        remark = remark_value(comment, comment_file)
        day: date | None = finished_date.date() if finished_date is not None else None
        hours = hours_value(consumed_hours)

        async def run(app: ZentaoApplication) -> OperationResult:
            plan = await app.task_writes.plan(
                task_id,
                TaskWriteAction.FINISH,
                patch,
                remark,
                finished_date=day,
                consumed_hours=hours,
            )
            return await finish_plan(app, plan, output, execute_now)

        execute(context, "project.task.finish", run)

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
        ensure_output_available(output)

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
