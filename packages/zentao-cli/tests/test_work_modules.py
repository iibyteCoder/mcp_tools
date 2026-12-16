from copy import deepcopy
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest

from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.bootstrap.work import create_work_services
from zentao_cli.domain import CommandError
from zentao_cli.modules.efforts.adapters import LegacyEffortAdapter
from zentao_cli.modules.efforts.models import EffortInput
from zentao_cli.modules.tasks.adapters import LegacyTaskAdapter
from zentao_cli.modules.tasks.enums import TaskStatus
from zentao_cli.modules.tasks.models import TaskEdit
from zentao_cli.platform.operations.store import OperationStore


class Connection:
    backend_name = "legacy"

    def __init__(self, handler: Any) -> None:
        self.client = httpx.AsyncClient(
            base_url="https://fixture/", transport=httpx.MockTransport(handler)
        )
        self.backend = LegacySessionBackend(self.client)

    async def read(self, call: Any) -> Any:
        return await call(self.backend)

    async def write(self, call: Any) -> Any:
        return await call(self.backend)

    async def me(self) -> Any:
        return SimpleNamespace(account="alice")


@pytest.mark.parametrize("status", list(TaskStatus))
@pytest.mark.parametrize("multiple,parent", [(False, 0), (True, 0), (False, 5), (False, -1)])
async def test_task_inspection_and_plan_share_edit_eligibility(
    vendor: Any, tmp_path: Path, status: TaskStatus, multiple: bool, parent: int
) -> None:
    task, _, requests, handler = vendor
    task.update(status=status.value, parent=parent, team=["alice"] if multiple else [])
    connection = Connection(handler)
    services = create_work_services(
        connection,
        OperationStore(tmp_path, "fixture"),  # type: ignore[arg-type]
    )
    expected = (
        not multiple
        and parent == 0
        and status in {TaskStatus.WAIT, TaskStatus.DOING, TaskStatus.PAUSE}
    )
    try:
        inspection = await services.tasks.inspect(7)
        assert inspection.supported_target is expected
        if expected:
            await services.tasks.plan(7, TaskEdit(name="Updated"))
        else:
            with pytest.raises(CommandError, match="open|single-person"):
                await services.tasks.plan(7, TaskEdit(name="Updated"))
        assert all(request.method == "GET" for request in requests)
    finally:
        await connection.client.aclose()


@pytest.fixture
def vendor() -> Any:
    task = {
        "id": 7,
        "project": 3,
        "name": "Task",
        "status": "doing",
        "assignedTo": "alice",
        "estimate": "4",
        "consumed": "0",
        "left": "4",
        "lastEditedDate": "2026-09-01",
    }
    estimates: list[dict[str, Any]] = []
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST":
            return httpx.Response(200, text="<script>location='task-view-7.html'</script>")
        if "recordEstimate" in request.url.path:
            return httpx.Response(200, json={"estimates": deepcopy(estimates)})
        if "project-task" in request.url.path:
            return httpx.Response(200, json={"tasks": [deepcopy(task)]})
        return httpx.Response(200, json={"task": deepcopy(task)})

    return task, estimates, requests, handler


async def test_read_vendor_routes_and_exact_decimal(vendor: Any) -> None:
    task, estimates, requests, handler = vendor
    estimates.append(
        {
            "id": 1,
            "task": 7,
            "account": "alice",
            "date": "2026-09-04",
            "consumed": "0.1",
            "left": "3.9",
            "work": "中文",
        }
    )
    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    assert (await adapter.list(3))[0].id == 7
    assert (await LegacyEffortAdapter(adapter).list(7))[0].hours == Decimal("0.1")
    assert requests[0].url.path == "/project-task-3-all-0-id_asc-0-100-1.json"
    assert requests[1].url.path == "/task-recordEstimate-7.json"
    await connection.client.aclose()


async def test_effort_array_form_and_utf8(vendor: Any) -> None:
    _, _, requests, handler = vendor
    connection = Connection(handler)
    effort = LegacyEffortAdapter(LegacyTaskAdapter(connection))  # type: ignore[arg-type]
    value = EffortInput(
        work_date=date(2026, 9, 4), hours=Decimal("0.25"), remaining=Decimal("3.75"), work="中文"
    )
    await effort.add(7, value)
    assert requests[-1].url.path == "/task-recordEstimate-7.json"
    assert b"consumed%5B1%5D=0.25" in requests[-1].content
    assert b"work%5B1%5D=%E4%B8%AD%E6%96%87" in requests[-1].content
    await effort.edit(9, value)
    assert requests[-1].url.path == "/task-editEstimate-9.json"
    assert b"account" not in requests[-1].content
    await connection.client.aclose()


async def test_plans_stale_rejected_no_posts(vendor: Any, tmp_path: Path) -> None:
    task, _, requests, handler = vendor
    connection = Connection(handler)
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    plan = await services.tasks.plan(7, TaskEdit(name="new"))
    assert not any(request.method == "POST" for request in requests)
    task["name"] = "changed by someone"
    with pytest.raises(CommandError, match="请重新生成计划") as raised:
        await services.tasks.apply(plan)
    assert raised.value.code == "PLAN_STALE"
    assert not any(request.method == "POST" for request in requests)
    await connection.client.aclose()


async def test_uncertain_write_never_replayed(vendor: Any, tmp_path: Path) -> None:
    _, _, requests, handler = vendor
    connection = Connection(handler)
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    plan = await services.efforts.plan_effort(
        7,
        EffortInput(
            work_date=date(2026, 9, 4), hours=Decimal("0.1"), remaining=Decimal("3"), work="x"
        ),
    )
    for _ in range(2):
        with pytest.raises(CommandError) as error:
            await services.efforts.apply(plan)
        assert error.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert sum(request.method == "POST" for request in requests) == 1
    await connection.client.aclose()


async def test_daily_date_author_scope_and_edit_ownership(vendor: Any, tmp_path: Path) -> None:
    _, estimates, _, handler = vendor
    for number, account, day, hours in [
        (1, "alice", "2026-09-04", "0.1"),
        (2, "alice", "2026-09-04", "0.2"),
        (3, "bob", "2026-09-04", "9"),
        (4, "alice", "2026-09-03", "8"),
    ]:
        estimates.append(
            {
                "id": number,
                "task": 7,
                "account": account,
                "date": day,
                "consumed": hours,
                "left": "4",
                "work": "x",
            }
        )
    connection = Connection(handler)
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    report = await services.daily.show((7, 7), date(2026, 9, 4))
    assert report.hours == Decimal("0.3")
    assert len(report.items) == 2
    assert len((await services.efforts.list_efforts(7, "me")).items) == 3
    with pytest.raises(CommandError) as error:
        await services.effort_edits.plan_effort(
            7,
            EffortInput(
                work_date=date(2026, 9, 4), hours=Decimal(1), remaining=Decimal(1), work="x"
            ),
            3,
        )
    assert error.value.code == "NOT_OWN_EFFORT"
    connection.backend_name = "rest-v1"
    with pytest.raises(CommandError) as unsupported:
        await services.tasks.show(7)
    assert unsupported.value.code == "UNSUPPORTED_OPERATION"
    await connection.client.aclose()


async def test_task_description_form_preserves_relations_and_repeated_apply(
    vendor: Any, tmp_path: Path
) -> None:
    task, _, requests, original = vendor
    task.update({"module": 5, "story": 6, "parent": 0, "desc": "old"})

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            form = {key: value[0] for key, value in parse_qs(request.content.decode()).items()}
            assert form["story"] == "6" and form["module"] == "5"
            assert form["consumed"] == "0" and form["left"] == "4"
            task.update(form)
        return original(request)

    connection = Connection(handler)
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    plan = await services.tasks.plan(7, TaskEdit(description="中文内容"))
    assert plan["payload"]["description"] == "中文内容"
    record = services.tasks.store.read(plan["operation_id"])
    assert record is not None
    with pytest.raises(CommandError) as not_submitted:
        await services.tasks.verify(record)
    assert not_submitted.value.code == "OPERATION_NOT_SUBMITTED"
    assert (await services.tasks.apply(plan))["state"] == "verified"
    assert (await services.tasks.apply(plan))["state"] == "verified"
    assert sum(request.method == "POST" for request in requests) == 1
    await connection.client.aclose()


@pytest.mark.parametrize("correct_aggregate", [True, False])
async def test_effort_verify_requires_record_and_task_aggregate(
    vendor: Any, tmp_path: Path, correct_aggregate: bool
) -> None:
    task, estimates, requests, original = vendor

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            estimates.append(
                {
                    "id": 1,
                    "task": 7,
                    "account": "alice",
                    "date": "2026-09-04",
                    "consumed": "0.25",
                    "left": "3.75",
                    "work": "中文",
                }
            )
            if correct_aggregate:
                task.update({"consumed": "0.25", "left": "3.75"})
        return original(request)

    connection = Connection(handler)
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    value = EffortInput(
        work_date=date(2026, 9, 4), hours=Decimal("0.25"), remaining=Decimal("3.75"), work="中文"
    )
    plan = await services.efforts.plan_effort(7, value)
    if correct_aggregate:
        assert (await services.efforts.apply(plan))["state"] == "verified"
        assert (await services.efforts.apply(plan))["state"] == "verified"
    else:
        with pytest.raises(CommandError) as error:
            await services.efforts.apply(plan)
        assert error.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert sum(request.method == "POST" for request in requests) == 1
    await connection.client.aclose()


async def test_pagination_100_records_and_missing_identity(vendor: Any, tmp_path: Path) -> None:
    task, _, _, _ = vendor
    pages = []

    def handler(request: httpx.Request) -> httpx.Response:
        pages.append(request.url.path)
        if request.url.path.endswith("-1.json"):
            return httpx.Response(200, json={"tasks": [dict(task, id=i) for i in range(1, 101)]})
        return httpx.Response(200, json={"tasks": [dict(task, id=101)]})

    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    assert len(await adapter.list(3, 1000)) == 101
    assert pages[-1].endswith("-2.json")

    async def missing_identity() -> Any:
        return SimpleNamespace(account="")

    connection.me = missing_identity  # type: ignore[method-assign]
    with pytest.raises(CommandError) as error:
        await adapter.actor()
    assert error.value.code == "IDENTITY_REQUIRED"
    await connection.client.aclose()


def test_cli_edit_and_daily_discovery_without_auth() -> None:
    from click.testing import CliRunner

    from zentao_cli.presentation.cli import cli

    for command in [
        ("project", "task", "edit"),
        ("work", "effort", "add"),
        ("work", "effort", "edit"),
        ("work", "daily", "export"),
    ]:
        result = CliRunner().invoke(cli, [*command, "--help"])
        assert result.exit_code == 0, result.output
    assert (
        "--description-file"
        in CliRunner().invoke(cli, ["project", "task", "edit", "--help"]).output
    )


def test_cli_effort_add_and_edit_bind_values(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio
    from unittest.mock import AsyncMock

    from click.testing import CliRunner

    from zentao_cli.presentation import work_commands as commands
    from zentao_cli.presentation.cli import cli

    planner = AsyncMock(return_value={"operation": "effort.edit-own"})
    app = SimpleNamespace(
        efforts=SimpleNamespace(plan_effort=planner),
        effort_edits=SimpleNamespace(plan_effort=planner),
    )

    def execute(context: Any, command: str, operation: Any) -> None:
        asyncio.run(operation(app))

    monkeypatch.setattr(commands, "execute", execute)
    for verb in (["add"], ["edit", "12"]):
        result = CliRunner().invoke(
            cli,
            [
                "work",
                "effort",
                *verb,
                "--task-id",
                "7",
                "--date",
                "2026-09-04",
                "--hours",
                "0.25",
                "--remaining",
                "3.75",
                "--content",
                "中文",
            ],
        )
        assert result.exit_code == 0, (result.output, result.exception)
    assert planner.await_args.args[0] == 7
    assert planner.await_args.args[1].hours == Decimal("0.25")
    assert planner.await_args.args[2] == 12


async def test_plan_roundtrip_preserves_wire_values_and_resource_types(
    vendor: Any, tmp_path: Path
) -> None:
    from zentao_cli.modules.efforts.enums import EffortOperation
    from zentao_cli.modules.efforts.models import EffortPlan
    from zentao_cli.modules.tasks.enums import TaskOperation, TaskStatus
    from zentao_cli.modules.tasks.models import TaskPlan

    connection = Connection(vendor[3])
    services = create_work_services(connection, OperationStore(tmp_path, "scope"))  # type: ignore[arg-type]
    document = await services.tasks.plan(7, TaskEdit(name="new"))
    plan = TaskPlan.model_validate(document)
    assert plan.operation is TaskOperation.EDIT
    assert plan.before.task.status is TaskStatus.DOING
    assert plan.effects.expected_remaining == Decimal(4)
    assert plan.model_dump(mode="json") == document
    assert document["operation"] == "task.edit"
    assert document["effects"]["expected_remaining"] == "4"
    effort_document = await services.efforts.plan_effort(
        7,
        EffortInput(
            work_date=date(2026, 9, 4), hours=Decimal("0.25"), remaining=Decimal("3.75"), work="x"
        ),
    )
    effort = EffortPlan.model_validate(effort_document)
    assert effort.operation is EffortOperation.ADD
    assert effort.model_dump(mode="json") == effort_document
    await connection.client.aclose()


def test_invalid_task_status_rejected_but_empty_read_effort_preserved() -> None:
    from pydantic import ValidationError

    from zentao_cli.modules.efforts.models import Effort
    from zentao_cli.modules.tasks.models import Task

    with pytest.raises(ValidationError):
        Task.model_validate({"id": 1, "project_id": 1, "name": "x", "status": "typo"})
    value = {
        "id": 1,
        "task_id": 1,
        "account": "alice",
        "work_date": "2026-09-04",
        "hours": "0",
        "remaining": "2",
        "work": "",
    }
    assert Effort.model_validate(value).work == ""
    with pytest.raises(ValidationError):
        EffortInput.model_validate(
            {key: value[key] for key in ("work_date", "hours", "remaining", "work")}
        )


@pytest.mark.parametrize("state", ["planned", "sending", "unknown"])
async def test_early_v1_task_plan_recovers_without_rewriting_digest(
    vendor: Any, tmp_path: Path, state: str
) -> None:
    from uuid import uuid4

    from zentao_cli.platform.digests import content_digest

    task, _, requests, original = vendor

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            task["name"] = "new"
        return original(request)

    connection = Connection(handler)
    store = OperationStore(tmp_path, "scope")
    services = create_work_services(connection, store)  # type: ignore[arg-type]
    legacy = await services.tasks.plan(7, TaskEdit(name="new"))
    legacy["operation_id"] = str(uuid4())
    legacy["effects"].pop("expected_status")
    legacy["effects"].pop("expected_remaining")
    # Old plans may also omit fields whose defaults are added by current models.
    legacy["before"]["task"].pop("description")
    legacy["before"]["task"].pop("opened_by")
    frozen = deepcopy(legacy)
    digest = content_digest(legacy)
    record = store.create(legacy["operation_id"], legacy["operation"], legacy)
    record["state"] = state
    store.save(record)
    if state == "planned":
        with pytest.raises(CommandError) as error:
            await services.tasks.verify(record)
        assert error.value.code == "OPERATION_NOT_SUBMITTED"
        assert (await services.tasks.resume(record))["state"] == "verified"
    else:
        task["name"] = "new"
        assert (await services.tasks.verify(record))["state"] == "verified"
        assert (await services.tasks.resume(record))["state"] == "verified"
    saved = store.read(legacy["operation_id"])
    assert saved is not None
    assert saved["plan"] == frozen
    assert saved["plan_digest"] == digest
    assert sum(request.method == "POST" for request in requests) == (1 if state == "planned" else 0)
    await connection.client.aclose()
