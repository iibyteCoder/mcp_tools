"""Table-driven coverage for the declared task write actions.

Every route, vendor key, outcome and error code comes from the enums and the
declaration tables: a rename there must fail these assertions instead of
silently passing on a stale literal.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
import pytest

from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.application.capabilities import capability_catalog
from zentao_cli.bootstrap.work import create_work_services
from zentao_cli.domain import ApiError, CommandError
from zentao_cli.domain.errors import ErrorCode, ExitCode, VendorRejectedError
from zentao_cli.modules.tasks.adapters import LegacyTaskAdapter
from zentao_cli.modules.tasks.enums import (
    TaskActionField,
    TaskActionType,
    TaskError,
    TaskOperation,
    TaskStatus,
    TaskVendorField,
    TaskWriteAction,
    TaskWriteOutcome,
)
from zentao_cli.modules.tasks.write_models import (
    DATE_FORMAT,
    EMPTY_DATE,
    SCHEMA_VERSION,
    ZERO_HOURS,
    TaskWritePatch,
)
from zentao_cli.modules.tasks.write_specs import (
    TASK_FORM_FIELDS,
    action_spec,
    patch_entries,
)
from zentao_cli.platform.operations.models import OperationState, StepState
from zentao_cli.platform.operations.registry import OperationRegistry, OperationService
from zentao_cli.platform.operations.store import OperationStore

TASK_ID: Final = 7
PROJECT_ID: Final = 3
ACCOUNT: Final = "alice"

# Task view document keys the fake endpoint needs but that are not form fields;
# naming them once keeps vendor literals out of the assertions below.
_DOCUMENT_TASK: Final = "task"
_DOCUMENT_ACTIONS: Final = "actions"
_TASK_ID_KEY: Final = "id"
_TASK_OPENED_BY_KEY: Final = "openedBy"
_TASK_TEAM_KEY: Final = "team"

_REMARK: Final = "完成备注"
_EDIT_REMARK: Final = "编辑备注"

# Local ZenTao 12.5.3 finish validation messages (module/task/lang/zh-cn.php).
_VENDOR_ZERO_CONSUMED: Final = '"本次消耗"不能为0'
_VENDOR_CONSUMED_NUMBER: Final = '"本次消耗"必须为数字'
# 12.5.3 serves the nested failure as JSON text under a text/html content-type.
_VENDOR_HTML_HEADERS: Final = {"content-type": "text/html; Language=UTF-8;charset=UTF-8"}


def nested_failure(message: str) -> str:
    """The 12.5.3 envelope: outer status=success, JSON-string data with result=fail."""
    inner = json.dumps({"result": "fail", "message": [message]}, ensure_ascii=False)
    return json.dumps({"status": "success", "data": inner}, ensure_ascii=False)


class Vendor:
    """Minimal task endpoints: one view document and the two declared forms."""

    def __init__(
        self,
        *,
        status: TaskStatus = TaskStatus.DOING,
        team: tuple[str, ...] = (),
        parent: int = 0,
        finish_rejection: str | None = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self.posts: list[tuple[str, dict[str, str]]] = []
        self.timeout_posts = False
        self.ignore_posts = False
        self.finish_rejection = finish_rejection
        done = status is TaskStatus.DONE
        self.task: dict[str, Any] = {
            _TASK_ID_KEY: str(TASK_ID),
            _TASK_OPENED_BY_KEY: "lif",
            _TASK_TEAM_KEY: list(team),
            TaskVendorField.PROJECT.value: str(PROJECT_ID),
            TaskVendorField.MODULE.value: "0",
            TaskVendorField.STORY.value: "0",
            TaskVendorField.PARENT.value: str(parent),
            TaskVendorField.TYPE.value: "devel",
            TaskVendorField.PRI.value: "3",
            TaskVendorField.NAME.value: "原任务标题",
            TaskVendorField.DESC.value: "原描述",
            TaskVendorField.STATUS.value: status.value,
            TaskVendorField.ASSIGNED_TO.value: ACCOUNT,
            TaskVendorField.ESTIMATE.value: "4",
            TaskVendorField.CONSUMED.value: "0.4",
            TaskVendorField.LEFT.value: "0" if done else "4",
            TaskVendorField.EST_STARTED.value: EMPTY_DATE,
            TaskVendorField.REAL_STARTED.value: "2026-09-05",
            TaskVendorField.DEADLINE.value: EMPTY_DATE,
            TaskVendorField.FINISHED_DATE.value: "2026-12-01 10:00:00" if done else "",
            TaskVendorField.LAST_EDITED_DATE.value: "2026-09-07 09:45:47",
        }
        self.actions: dict[str, dict[str, str]] = {
            "1": {
                TaskActionField.ID.value: "1",
                TaskActionField.ACTOR.value: ACCOUNT,
                TaskActionField.ACTION.value: TaskActionType.EDITED.value,
                TaskActionField.COMMENT.value: "历史备注",
            }
        }

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if request.method == "POST":
            form = {
                key: value[0] for key, value in parse_qs(request.content.decode("utf-8")).items()
            }
            self.posts.append((request.url.path, form))
            if not self.ignore_posts:
                rejection = self._finish_rejection(request.url.path, form)
                if rejection is not None:
                    return httpx.Response(200, text=rejection, headers=_VENDOR_HTML_HEADERS)
                self._apply(request.url.path, form)
            if self.timeout_posts:
                # The vendor applied the write; the response never made it back.
                raise httpx.ReadTimeout("simulated transport timeout", request=request)
            return httpx.Response(200, text="<script>location='task-view.html'</script>")
        return httpx.Response(
            200,
            json={
                _DOCUMENT_TASK: copy.deepcopy(self.task),
                _DOCUMENT_ACTIONS: copy.deepcopy(self.actions),
            },
        )

    def _finish_rejection(self, path: str, form: Mapping[str, str]) -> str | None:
        """Mirror local ZenTao 12.5.3's finish validation of ``currentConsumed``.

        PHP ``empty("0")`` is true (rejected as zero) and a missing field fails
        ``is_numeric``; ``"0.0"`` is the same numeric zero that passes.
        """
        if path != f"/{TaskWriteAction.FINISH.route(TASK_ID)}":
            return None
        if self.finish_rejection is not None:
            return nested_failure(self.finish_rejection)
        current = form.get(TaskVendorField.CURRENT_CONSUMED.value, "").strip()
        try:
            value = Decimal(current)
        except InvalidOperation:
            return nested_failure(_VENDOR_CONSUMED_NUMBER)
        if value == ZERO_HOURS and current == "0":
            return nested_failure(_VENDOR_ZERO_CONSUMED)
        return None

    def _apply(self, path: str, form: Mapping[str, str]) -> None:
        if path == f"/{TaskWriteAction.FINISH.route(TASK_ID)}":
            # ZenTao 12.4.2 finish stores exactly the posted `consumed`; its page
            # JS computes the sum and `currentConsumed` is only a UI helper.
            self.task[TaskVendorField.CONSUMED.value] = form[TaskVendorField.CONSUMED.value]
            self.task[TaskVendorField.LEFT.value] = str(ZERO_HOURS)
            self.task[TaskVendorField.STATUS.value] = TaskStatus.DONE.value
            self.task[TaskVendorField.FINISHED_DATE.value] = (
                f"{form[TaskVendorField.FINISHED_DATE.value]} 15:00:00"
            )
            self.task[TaskVendorField.ASSIGNED_TO.value] = form[TaskVendorField.ASSIGNED_TO.value]
            self._record(TaskActionType.FINISHED, form.get(TaskVendorField.COMMENT.value, ""))
            return
        for field in (
            TaskVendorField.NAME,
            TaskVendorField.DESC,
            TaskVendorField.ASSIGNED_TO,
            TaskVendorField.PRI,
            TaskVendorField.ESTIMATE,
            TaskVendorField.LEFT,
            TaskVendorField.REAL_STARTED,
            TaskVendorField.DEADLINE,
            TaskVendorField.STATUS,
        ):
            if field.value in form:
                self.task[field.value] = form[field.value]
        self._record(TaskActionType.EDITED, form.get(TaskVendorField.COMMENT.value, ""))

    def _record(self, kind: TaskActionType, comment: str) -> None:
        identifier = str(int(max(self.actions)) + 1)
        self.actions[identifier] = {
            TaskActionField.ID.value: identifier,
            TaskActionField.ACTOR.value: ACCOUNT,
            TaskActionField.ACTION.value: kind.value,
            TaskActionField.COMMENT.value: comment,
        }


class Connection:
    backend_name = "legacy"

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.client = httpx.AsyncClient(
            base_url="https://fixture/", transport=httpx.MockTransport(handler)
        )
        self.backend = LegacySessionBackend(self.client)

    async def read(self, call: Any) -> Any:
        return await call(self.backend)

    async def write(self, call: Any) -> Any:
        return await call(self.backend)

    async def me(self) -> Any:
        return SimpleNamespace(account=ACCOUNT)


@pytest.fixture
async def rig(tmp_path: Path) -> Any:
    """Build wired services per call so every test owns an isolated journal."""
    opened: list[Connection] = []

    def make(vendor: Vendor | None = None) -> Any:
        target = vendor or Vendor()
        connection = Connection(target.handler)
        store = OperationStore(tmp_path, "scope")
        services = create_work_services(connection, store)  # type: ignore[arg-type]
        registry = OperationRegistry()
        services.register_operations(registry)
        opened.append(connection)
        return services, OperationService(store, registry), target

    yield make
    for connection in opened:
        await connection.client.aclose()


def write_kwargs(action: TaskWriteAction, finished: date) -> dict[str, Any]:
    arguments: dict[str, Any] = {}
    if action is TaskWriteAction.FINISH:
        arguments["finished_date"] = finished
    return arguments


@pytest.mark.parametrize(
    ("action", "patch", "remark"),
    [
        (TaskWriteAction.FINISH, TaskWritePatch(), _REMARK),
        (TaskWriteAction.EDIT, TaskWritePatch(name="改后标题"), None),
    ],
)
async def test_plan_sends_no_write_request(
    rig: Any, action: TaskWriteAction, patch: TaskWritePatch, remark: str | None
) -> None:
    services, _, vendor = rig()
    plan = await services.task_writes.plan(
        TASK_ID, action, patch, remark, **write_kwargs(action, date(2026, 12, 16))
    )
    assert plan["schema_version"] == SCHEMA_VERSION
    assert plan["operation"] == action.operation
    assert plan["action"] == action
    assert plan["already_satisfied"] is False
    assert vendor.posts == []
    assert all(request.method == "GET" for request in vendor.requests)


async def test_finish_posts_one_declared_form_and_reads_it_back(rig: Any) -> None:
    services, ops, vendor = rig()
    patch = TaskWritePatch(assigned_to="bob")
    finished = date(2026, 12, 16)
    plan = await services.task_writes.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        patch,
        _REMARK,
        finished_date=finished,
        consumed_hours=Decimal("0.5"),
    )
    result = await ops.apply(plan)

    assert len(vendor.posts) == 1
    path, form = vendor.posts[0]
    assert path == f"/{TaskWriteAction.FINISH.route(TASK_ID)}"
    spec = action_spec(TaskWriteAction.FINISH)
    allowed = (
        {key.value for key in spec.form_fields}
        | {key.value for key in spec.fixed_fields}
        | {field_spec.vendor.value for field_spec, _ in patch_entries(patch)}
        | {
            TaskVendorField.CURRENT_CONSUMED.value,
            TaskVendorField.FINISHED_DATE.value,
            TaskVendorField.COMMENT.value,
        }
    )
    assert set(form) <= allowed
    assert set(form) >= {
        TaskVendorField.ASSIGNED_TO.value,
        TaskVendorField.CONSUMED.value,
        TaskVendorField.STATUS.value,
        TaskVendorField.CURRENT_CONSUMED.value,
        TaskVendorField.FINISHED_DATE.value,
        TaskVendorField.COMMENT.value,
    }
    assert form[TaskVendorField.STATUS.value] == TaskStatus.DONE.value
    assert form[TaskVendorField.CONSUMED.value] == str(Decimal("0.4") + Decimal("0.5"))
    assert form[TaskVendorField.CURRENT_CONSUMED.value] == "0.5"
    assert form[TaskVendorField.FINISHED_DATE.value] == finished.strftime(DATE_FORMAT)
    assert form[TaskVendorField.COMMENT.value] == _REMARK
    assert form[TaskVendorField.ASSIGNED_TO.value] == "bob"

    assert result["outcome"] == TaskWriteOutcome.FINISHED
    assert result["status"] == TaskStatus.DONE
    assert result["expected"]["consumed"] == str(Decimal("0.4") + Decimal("0.5"))
    assert vendor.task[TaskVendorField.CONSUMED.value] == str(Decimal("0.4") + Decimal("0.5"))
    assert result["expected"]["remaining"] == str(ZERO_HOURS)
    assert result["expected"]["finished_date"] == finished.strftime(DATE_FORMAT)
    assert result["action_id"] == int(max(vendor.actions))

    await ops.apply(plan)
    assert len(vendor.posts) == 1


async def test_finish_posting_stale_consumed_is_a_verification_failure(
    rig: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: 12.4.2 ignores currentConsumed, so a stale base must be caught."""

    services, ops, vendor = rig()
    engine = services.task_writes
    original_fields = engine._fields

    def stale_consumed(plan: Any) -> Mapping[str, str]:
        fields = dict(original_fields(plan))
        if plan.action is TaskWriteAction.FINISH:
            fields[TaskVendorField.CONSUMED.value] = plan.before.form[
                TaskVendorField.CONSUMED.value
            ]
        return fields

    monkeypatch.setattr(engine, "_fields", stale_consumed)
    plan = await engine.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        TaskWritePatch(),
        _REMARK,
        finished_date=date(2026, 12, 16),
        consumed_hours=Decimal("0.5"),
    )

    with pytest.raises(CommandError) as error:
        await ops.apply(plan)

    assert error.value.code == ErrorCode.VERIFICATION_FAILED
    assert len(vendor.posts) == 1
    path, form = vendor.posts[0]
    assert path == f"/{TaskWriteAction.FINISH.route(TASK_ID)}"
    # The bug's wire value: stale base consumed, with currentConsumed only as UI noise.
    assert form[TaskVendorField.CONSUMED.value] == "0.4"
    assert form[TaskVendorField.CURRENT_CONSUMED.value] == "0.5"
    assert vendor.task[TaskVendorField.CONSUMED.value] == "0.4"


async def test_edit_posts_patch_and_edit_remark_once(rig: Any) -> None:
    services, ops, vendor = rig()
    patch = TaskWritePatch(name="改后标题", remaining=Decimal("8"), description="新的描述")
    plan = await services.task_writes.plan(TASK_ID, TaskWriteAction.EDIT, patch, _EDIT_REMARK)
    result = await ops.apply(plan)

    assert len(vendor.posts) == 1
    path, form = vendor.posts[0]
    assert path == f"/{TaskWriteAction.EDIT.route(TASK_ID)}"
    allowed = {field.value for field in TASK_FORM_FIELDS} | {TaskVendorField.COMMENT.value}
    assert set(form) <= allowed
    assert form[TaskVendorField.NAME.value] == "改后标题"
    assert form[TaskVendorField.LEFT.value] == "8"
    assert form[TaskVendorField.DESC.value] == "新的描述"
    assert form[TaskVendorField.CONSUMED.value] == "0.4"
    assert form[TaskVendorField.COMMENT.value] == _EDIT_REMARK

    assert result["outcome"] == TaskWriteOutcome.EDITED
    assert result["action_id"] == int(max(vendor.actions))
    assert vendor.task[TaskVendorField.NAME.value] == "改后标题"


async def test_precondition_drift_rejected_before_any_post(rig: Any) -> None:
    services, ops, vendor = rig()
    plan = await services.task_writes.plan(
        TASK_ID, TaskWriteAction.EDIT, TaskWritePatch(name="改后标题")
    )
    vendor.task[TaskVendorField.CONSUMED.value] = "1.5"

    with pytest.raises(CommandError) as error:
        await ops.apply(plan)
    assert error.value.code == ErrorCode.PLAN_STALE
    assert vendor.posts == []


async def test_readback_mismatch_is_a_verification_failure(rig: Any) -> None:
    services, ops, vendor = rig()
    vendor.ignore_posts = True
    plan = await services.task_writes.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        TaskWritePatch(),
        _REMARK,
        finished_date=date(2026, 12, 16),
    )

    with pytest.raises(CommandError) as error:
        await ops.apply(plan)
    assert error.value.code == ErrorCode.VERIFICATION_FAILED
    assert len(vendor.posts) == 1


async def test_transport_timeout_is_adopted_by_readback_without_retry(rig: Any) -> None:
    services, ops, vendor = rig()
    vendor.timeout_posts = True
    plan = await services.task_writes.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        TaskWritePatch(),
        _REMARK,
        finished_date=date(2026, 12, 16),
    )

    result = await ops.apply(plan)
    assert result["recovered_after_transport_error"] is True
    assert result["outcome"] == TaskWriteOutcome.FINISHED
    assert len(vendor.posts) == 1

    again = await ops.apply(plan)
    assert again["outcome"] == TaskWriteOutcome.FINISHED
    assert len(vendor.posts) == 1


@pytest.mark.parametrize("action", [TaskWriteAction.FINISH, TaskWriteAction.EDIT])
async def test_satisfied_target_plans_and_applies_without_writing(
    rig: Any, action: TaskWriteAction
) -> None:
    vendor = Vendor(
        status=TaskStatus.DONE if action is TaskWriteAction.FINISH else TaskStatus.DOING
    )
    services, ops, vendor = rig(vendor)
    patch = (
        TaskWritePatch()
        if action is TaskWriteAction.FINISH
        else TaskWritePatch(name=vendor.task[TaskVendorField.NAME.value])
    )
    remark = _REMARK if action is TaskWriteAction.FINISH else None
    plan = await services.task_writes.plan(
        TASK_ID, action, patch, remark, **write_kwargs(action, date(2026, 12, 16))
    )

    assert plan["already_satisfied"] is True
    assert vendor.posts == []
    result = await ops.apply(plan)
    assert result["outcome"] == TaskWriteOutcome.ALREADY_SATISFIED
    assert vendor.posts == []


@pytest.mark.parametrize(
    "vendor_kwargs",
    [
        {"team": (ACCOUNT, "bob")},
        {"parent": 5},
        {"status": TaskStatus.CLOSED},
    ],
)
@pytest.mark.parametrize("action", [TaskWriteAction.FINISH, TaskWriteAction.EDIT])
async def test_unsupported_targets_are_rejected_at_plan(
    rig: Any, action: TaskWriteAction, vendor_kwargs: dict[str, Any]
) -> None:
    services, _, vendor = rig(Vendor(**vendor_kwargs))
    patch = (
        TaskWritePatch() if action is TaskWriteAction.FINISH else TaskWritePatch(name="改后标题")
    )
    remark = _REMARK if action is TaskWriteAction.FINISH else None

    with pytest.raises(CommandError) as error:
        await services.task_writes.plan(
            TASK_ID, action, patch, remark, **write_kwargs(action, date(2026, 12, 16))
        )
    assert error.value.code == TaskError.TASK_WRITE_UNSUPPORTED
    assert vendor.posts == []


@pytest.mark.parametrize(
    ("patch", "remark", "code"),
    [
        (TaskWritePatch(estimate=Decimal("2")), _REMARK, TaskError.FIELD_NOT_ALLOWED),
        (TaskWritePatch(), None, TaskError.COMMENT_REQUIRED),
    ],
)
async def test_finish_rejects_foreign_fields_and_missing_remark(
    rig: Any, patch: TaskWritePatch, remark: str | None, code: TaskError
) -> None:
    services, _, vendor = rig()

    with pytest.raises(CommandError) as error:
        await services.task_writes.plan(TASK_ID, TaskWriteAction.FINISH, patch, remark)
    assert error.value.code == code
    assert vendor.requests == []


def legacy_task_plan() -> dict[str, Any]:
    """Synthetic zentao-cli.task-plan/v1 document: the retired v1 edit plan shape."""

    return {
        "schema_version": "zentao-cli.task-plan/v1",
        "operation": TaskOperation.EDIT,
        "operation_id": str(uuid4()),
        "scope": "scope",
        "actor": ACCOUNT,
        "target_id": TASK_ID,
        "before": {
            "task": {
                "id": TASK_ID,
                "project_id": PROJECT_ID,
                "name": "旧任务标题",
                "status": "doing",
            },
            "form": {},
            "multiple": False,
            "actions": [],
        },
        "payload": {
            "name": "旧计划改名",
            "assigned_to": None,
            "remaining": None,
            "description": None,
        },
        "effects": {"expected_status": None, "expected_remaining": "4"},
    }


async def test_registered_handlers_cover_new_actions_and_reject_v1_journals(rig: Any) -> None:
    services, ops, vendor = rig()
    assert set(services.task_writes.operation) == {TaskOperation.EDIT, TaskOperation.FINISH}
    assert TaskOperation.FINISH in {item.operation for item in capability_catalog()}

    legacy = legacy_task_plan()
    identifier = legacy["operation_id"]
    with pytest.raises(CommandError) as rejected:
        await ops.apply(legacy)
    assert rejected.value.code == ErrorCode.UNSUPPORTED_RECORD
    assert rejected.value.details == {"operation_id": identifier}
    assert vendor.requests == []

    store = services.task_writes.store
    record = store.create(identifier, TaskOperation.EDIT, legacy)
    record["state"] = OperationState.UNKNOWN
    record["steps"] = {"submit": {"state": StepState.UNKNOWN}}
    store.save(record)
    for replay in (lambda: ops.verify(identifier), lambda: ops.resume(identifier)):
        with pytest.raises(CommandError) as rejected:
            await replay()
        assert rejected.value.code == ErrorCode.UNSUPPORTED_RECORD
        assert rejected.value.details == {"operation_id": identifier}
    assert vendor.requests == []
    assert vendor.posts == []


@pytest.mark.parametrize("hours", [None, ZERO_HOURS])
async def test_zero_hour_finish_is_verified_against_strict_1253_vendor(
    rig: Any, hours: Decimal | None
) -> None:
    """12.5.3 rejects currentConsumed=0; zero hours must post the accepted zero form."""
    services, ops, vendor = rig()
    before_consumed = vendor.task[TaskVendorField.CONSUMED.value]
    finished = date(2026, 12, 16)
    plan = await services.task_writes.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        TaskWritePatch(),
        _REMARK,
        finished_date=finished,
        consumed_hours=hours,
    )
    result = await ops.apply(plan)

    assert result["verified"] is True
    assert result["outcome"] == TaskWriteOutcome.FINISHED
    assert result["expected"]["consumed"] == before_consumed
    assert result["expected"]["remaining"] == str(ZERO_HOURS)
    assert len(vendor.posts) == 1
    path, form = vendor.posts[0]
    assert path == f"/{TaskWriteAction.FINISH.route(TASK_ID)}"
    # Probe evidence/W10/probe-finish-zero.txt: 12.5.3 accepts the numeric zero
    # "0.0" (empty("0") is true, empty("0.0") is false); consumed stays the total.
    assert form[TaskVendorField.CURRENT_CONSUMED.value] == "0.0"
    assert form[TaskVendorField.CONSUMED.value] == before_consumed
    assert vendor.task[TaskVendorField.STATUS.value] == TaskStatus.DONE.value
    assert vendor.task[TaskVendorField.CONSUMED.value] == before_consumed
    assert vendor.task[TaskVendorField.LEFT.value] == str(ZERO_HOURS)
    assert vendor.task[TaskVendorField.FINISHED_DATE.value].startswith(finished.isoformat())
    finished_rows = [
        row
        for row in vendor.actions.values()
        if row[TaskActionField.ACTION.value] == TaskActionType.FINISHED.value
    ]
    assert len(finished_rows) == 1
    assert finished_rows[0][TaskActionField.COMMENT.value] == _REMARK
    assert result["action_id"] == int(finished_rows[0][TaskActionField.ID.value])


async def test_nested_vendor_failure_is_rejected_and_never_resent(rig: Any) -> None:
    vendor = Vendor(finish_rejection="本次消耗不能为0")
    services, ops, vendor = rig(vendor)
    plan = await services.task_writes.plan(
        TASK_ID,
        TaskWriteAction.FINISH,
        TaskWritePatch(),
        _REMARK,
        finished_date=date(2026, 12, 16),
    )
    operation_id = plan["operation_id"]

    with pytest.raises(CommandError) as error:
        await ops.apply(plan)

    assert error.value.code == ErrorCode.API_ERROR
    assert error.value.exit_code == ExitCode.API
    assert "禅道拒绝本次写入" in error.value.message
    assert "本次消耗不能为0" in error.value.message
    assert error.value.details["operation_id"] == operation_id
    assert error.value.details["error_type"] == "VendorRejectedError"
    assert error.value.details["retry_safe"] is False
    assert error.value.details["recovery"] == "plan"
    # One POST; it is the last vendor request, so no read-back followed the refusal.
    assert len(vendor.posts) == 1
    assert vendor.requests[-1].method == "POST"
    record = services.task_writes.store.read(operation_id)
    assert record is not None
    assert record["state"] == OperationState.REJECTED
    assert record["steps"]["submit"]["state"] == StepState.REJECTED

    for replay in (lambda: ops.apply(plan), lambda: ops.verify(operation_id)):
        with pytest.raises(CommandError) as again:
            await replay()
        assert again.value.code == ErrorCode.PRECONDITION_FAILED
        assert again.value.code != ErrorCode.OUTCOME_UNKNOWN
        assert "已被禅道拒绝" in again.value.message
        assert again.value.details["recovery"] == "plan"
    assert len(vendor.posts) == 1
    assert services.task_writes.store.read(operation_id) == record


async def test_adapter_nested_json_failure_raises_vendor_rejected() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            text=nested_failure("本次消耗不能为0"),
            headers=_VENDOR_HTML_HEADERS,
        )

    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    try:
        with pytest.raises(VendorRejectedError) as error:
            await adapter.post(f"task-finish-{TASK_ID}.json", {"consumed": "0.0"})
        assert "本次消耗不能为0" in str(error.value)
        assert len(requests) == 1
    finally:
        await connection.client.aclose()


async def test_adapter_script_locator_is_not_a_vendor_rejection() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<script>location='task-view-7.html'</script>")

    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    try:
        await adapter.post(f"task-finish-{TASK_ID}.json", {"consumed": "0.0"})
    finally:
        await connection.client.aclose()


async def test_adapter_nested_success_result_is_not_a_rejection() -> None:
    body = json.dumps(
        {"status": "success", "data": json.dumps({"result": "success", "message": []})},
        ensure_ascii=False,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body, headers=_VENDOR_HTML_HEADERS)

    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    try:
        await adapter.post(f"task-finish-{TASK_ID}.json", {"consumed": "0.5"})
    finally:
        await connection.client.aclose()


async def test_adapter_top_level_failed_envelope_stays_api_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"status": "failed", "reason": "服务器忙"},
            headers={"content-type": "application/json"},
        )

    connection = Connection(handler)
    adapter = LegacyTaskAdapter(connection)  # type: ignore[arg-type]
    try:
        with pytest.raises(ApiError) as error:
            await adapter.post(f"task-finish-{TASK_ID}.json", {"consumed": "0.5"})
        assert not isinstance(error.value, VendorRejectedError)
        assert str(error.value) == "Vendor rejected mutation"
    finally:
        await connection.client.aclose()
