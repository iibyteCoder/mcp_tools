from datetime import date
from decimal import Decimal

import pytest

from zentao_cli.domain import CommandError
from zentao_cli.modules.efforts.models import Effort
from zentao_cli.modules.tasks.models import Task, TaskListResult
from zentao_cli.workflows.daily import DailyService
from zentao_cli.workflows.daily.models import Coverage, DailyFailure, ExportFormat, FailureKind


async def test_daily_rejects_oversized_explicit_scope_before_reading(monkeypatch):
    monkeypatch.setattr("zentao_cli.workflows.daily.service.MAX_TASKS", 2)

    class UnreadEfforts(Efforts):
        async def records(self, *args):
            pytest.fail("Over-limit scope must not start effort reads")

    with pytest.raises(CommandError) as error:
        await DailyService(UnreadEfforts(), Tasks()).show((1, 2, 3), date(2026, 9, 4))
    assert error.value.code == "READ_LIMIT_EXCEEDED"


class Tasks:
    def __init__(self):
        self.port = self

    async def project_ids(self):
        return [9]

    async def list(self, project, limit, assigned_to=None):
        assert assigned_to is None
        return TaskListResult(
            items=(
                Task(id=7, project_id=9, name="已转派任务", assigned_to="other", status="closed"),
            ),
            limit=limit,
            possibly_truncated=False,
        )


class Efforts:
    def __init__(self):
        self.port = self

    async def actor(self):
        return "alice"

    async def records(self, task_id, actor, day):
        assert actor == "alice"
        return [
            Effort.model_validate(row)
            for row in [
                {
                    "id": 12,
                    "task_id": task_id,
                    "hours": "0.1",
                    "work": "核对结果",
                    "work_date": day.isoformat(),
                    "account": actor,
                    "remaining": "5",
                },
                {
                    "id": 13,
                    "task_id": task_id,
                    "hours": "0.2",
                    "work": "补充说明",
                    "work_date": day.isoformat(),
                    "account": actor,
                    "remaining": "4",
                },
            ]
        ]


async def test_daily_discovers_closed_reassigned_tasks_and_sums_exact_hours():
    data = await DailyService(Efforts(), Tasks()).show((), date(2026, 9, 4), "me")
    assert data.hours == Decimal("0.3")
    assert data.complete is True
    assert data.task_ids == (7,)
    assert data.coverage is Coverage.VISIBLE_PROJECTS


async def test_daily_marks_incomplete_scope_on_failed_task():
    class Failed(Efforts):
        async def records(self, task_id, actor, day):
            if task_id == 8:
                raise OSError("network")
            return await super().records(task_id, actor, day)

    data = await DailyService(Failed(), Tasks()).show((7, 8, 7), date(2026, 9, 4))
    assert data.hours == Decimal("0.3")
    assert data.complete is False
    assert data.failures == (DailyFailure(kind=FailureKind.TASK, id=8, code="READ_FAILED"),)


async def test_daily_markdown_export_is_readable_and_preserves_hours(tmp_path):
    output = tmp_path / "daily.md"
    result = await DailyService(Efforts(), Tasks()).export((7,), date(2026, 9, 4), None, output)
    content = output.read_text(encoding="utf-8")
    assert "2026-09-04" in content
    assert "核对结果" in content
    assert "0.3" in content
    assert result.complete is True


async def test_daily_json_export_preserves_protocol_and_decimal_precision(tmp_path):
    import json

    output = tmp_path / "daily.json"
    result = await DailyService(Efforts(), Tasks()).export(
        (7,), date(2026, 9, 4), None, output, format=ExportFormat.JSON
    )
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["hours"] == "0.3"
    assert payload["work_date"] == "2026-09-04"
    assert payload["remaining_is_additive"] is False
    assert payload["coverage"] == "explicit-scope"
    assert payload["items"][0]["work"] == "核对结果"
    assert result.count == 2
