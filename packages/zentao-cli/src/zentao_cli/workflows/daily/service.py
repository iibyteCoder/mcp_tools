"""Daily read workflow over public task and effort services."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from pathlib import Path

from zentao_cli.domain import CommandError
from zentao_cli.files import write_json_atomic
from zentao_cli.modules.efforts.service import EffortService
from zentao_cli.modules.tasks.limits import MAX_TASKS_PER_PROJECT
from zentao_cli.modules.tasks.service import TaskService
from zentao_cli.security import sanitize_external

from .limits import EFFORT_READ_CONCURRENCY, MAX_PROJECTS, MAX_TASKS
from .models import (
    Coverage,
    DailyEntry,
    DailyError,
    DailyExportResult,
    DailyFailure,
    DailyReport,
    ExportFormat,
    FailureKind,
)


class DailyService:
    def __init__(self, efforts: EffortService, tasks: TaskService) -> None:
        self.efforts, self.tasks = efforts, tasks

    async def show(
        self,
        task_ids: tuple[int, ...],
        work_date: date,
        account: str | None = None,
        project_ids: tuple[int, ...] = (),
    ) -> DailyReport:
        actor = await self.efforts.actor() if account is None or account == "me" else account
        selected = dict.fromkeys(task_ids)
        if len(selected) > MAX_TASKS:
            raise CommandError(DailyError.READ_LIMIT_EXCEEDED, "请减少 task-id 查询范围")
        projects = list(dict.fromkeys(project_ids))
        coverage = Coverage.EXPLICIT_SCOPE
        failures: list[DailyFailure] = []
        names: dict[int, str] = {}
        if not selected and not projects:
            projects = await self.tasks.project_ids()
            coverage = Coverage.VISIBLE_PROJECTS
        if len(projects) > MAX_PROJECTS:
            raise CommandError(DailyError.READ_LIMIT_EXCEEDED, "请通过 project-id 缩小日报范围")
        for project in projects:
            try:
                # Include closed/transferred tasks; the effort author determines daily ownership.
                task_result = await self.tasks.list(
                    project, MAX_TASKS_PER_PROJECT, assigned_to=None
                )
                if task_result.possibly_truncated:
                    failures.append(
                        DailyFailure(
                            kind=FailureKind.PROJECT, id=project, code=DailyError.READ_TRUNCATED
                        )
                    )
                for task in task_result.items:
                    selected[task.id] = None
                    names[task.id] = task.name
            except Exception as error:
                failures.append(
                    DailyFailure(
                        kind=FailureKind.PROJECT,
                        id=project,
                        code=error.code
                        if isinstance(error, CommandError)
                        else DailyError.READ_FAILED,
                    )
                )
            if len(selected) > MAX_TASKS:
                raise CommandError(
                    DailyError.READ_LIMIT_EXCEEDED, "请通过 project-id 或 task-id 缩小日报范围"
                )
        items: list[DailyEntry] = []
        identifiers = list(selected)
        for offset in range(0, len(identifiers), EFFORT_READ_CONCURRENCY):
            batch = identifiers[offset : offset + EFFORT_READ_CONCURRENCY]
            results = await asyncio.gather(
                *(self.efforts.records(task, actor, work_date) for task in batch),
                return_exceptions=True,
            )
            for task_id, result in zip(batch, results, strict=True):
                if isinstance(result, BaseException):
                    failures.append(
                        DailyFailure(
                            kind=FailureKind.TASK,
                            id=task_id,
                            code=result.code
                            if isinstance(result, CommandError)
                            else DailyError.READ_FAILED,
                        )
                    )
                else:
                    items.extend(
                        DailyEntry(
                            id=row.id,
                            task_id=row.task_id,
                            account=row.account,
                            work_date=row.work_date,
                            hours=row.hours,
                            remaining=row.remaining,
                            work=row.work,
                            task_name=names.get(task_id, ""),
                        )
                        for row in result
                    )
        total = sum((item.hours for item in items), Decimal(0))
        return DailyReport(
            work_date=work_date,
            account=actor,
            task_ids=tuple(identifiers),
            project_ids=tuple(projects),
            hours=total,
            items=tuple(items),
            coverage=coverage,
            complete=not failures,
            failures=tuple(failures),
        )

    async def export(
        self,
        task_ids: tuple[int, ...],
        work_date: date,
        account: str | None,
        output: Path,
        project_ids: tuple[int, ...] = (),
        format: ExportFormat = ExportFormat.MARKDOWN,
    ) -> DailyExportResult:
        if not isinstance(format, ExportFormat):
            raise CommandError(DailyError.INVALID_FORMAT, "日报支持 markdown 或 json")
        if output.exists():
            raise CommandError(DailyError.OUTPUT_EXISTS, "输出文件已存在，请选择新路径")
        data = await self.show(task_ids, work_date, account, project_ids)
        if format is ExportFormat.JSON:
            write_json_atomic(output, data.model_dump(mode="json"))
        else:
            safe = DailyReport.model_validate(sanitize_external(data))
            lines = [
                f"# {safe.work_date} 工作记录",
                "",
                f"账号：{safe.account}",
                f"已读取工时合计：{safe.hours} h",
                f"查询范围：{safe.coverage}",
                f"范围内读取完整：{'是' if safe.complete else '否（以下为部分记录）'}",
                "",
            ]
            for row in safe.items:
                lines.extend(
                    [
                        f"## 任务 #{row.task_id} {row.task_name}",
                        "",
                        f"工时：{row.hours} h",
                        "",
                        row.work,
                        "",
                    ]
                )
            for failure in safe.failures:
                lines.append(f"未完整读取：{failure.kind} #{failure.id} ({failure.code})")
            output.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation prevents a concurrent export from overwriting another report.
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write("\n".join(lines) + "\n")
        return DailyExportResult(
            output=str(output.resolve()),
            count=len(data.items),
            hours=data.hours,
            complete=data.complete,
            failures=data.failures,
        )


__all__ = ["DailyService"]
