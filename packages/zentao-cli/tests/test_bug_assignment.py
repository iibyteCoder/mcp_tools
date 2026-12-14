from __future__ import annotations

import httpx
import pytest

from zentao_cli.domain import CommandError, IdentitySummary
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.assignment import BugAssignmentService
from zentao_cli.modules.bugs.mutation_models import BugAssignmentPlan
from zentao_cli.modules.bugs.permissions import permission_denied
from zentao_cli.platform.operations.models import OperationState
from zentao_cli.platform.operations.store import OperationStore


def detail(assigned_to: str = "alice", title: str = "示例 Bug"):
    return build_bug_detail(
        {
            "bug": {
                "id": 73882,
                "title": title,
                "status": "active",
                "assignedTo": assigned_to,
                "assignedDate": "2026-09-20 09:00:00",
                "openedBy": "tester",
                "openedDate": "2026-09-19 09:00:00",
                "product": 1,
                "project": 2,
                "severity": 2,
                "pri": 2,
                "steps": "复现步骤",
            },
            "users": {"alice": "Alice", "songmd": "Song"},
            "actions": {
                "1": {"id": 1, "actor": "tester", "action": "opened", "comment": ""}
            },
        }
    )


class Gateway:
    backend_name = "legacy"

    def __init__(self, *, timeout: bool = False, fail_read: bool = False) -> None:
        self.assigned_to = "alice"
        self.title = "示例 Bug"
        self.writes = 0
        self.timeout = timeout
        self.fail_read = fail_read

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account="operator", display_name="Operator")

    async def bug(self, bug_id: int):
        if self.fail_read and self.writes:
            raise httpx.ReadTimeout("readback unavailable")
        assert bug_id == 73882
        return detail(self.assigned_to, self.title)

    async def assign_bug(self, bug_id: int, assigned_to: str):
        assert bug_id == 73882
        self.writes += 1
        self.assigned_to = assigned_to
        if self.timeout:
            raise httpx.ReadTimeout("assignment response timed out")
        return {"accepted": True}


def workflow(tmp_path, gateway: Gateway) -> BugAssignmentService:
    return BugAssignmentService(gateway, OperationStore(tmp_path, "server-account"))


@pytest.mark.parametrize("value", [False, "0", "false", "FALSE"])
def test_vendor_permission_false_values_are_denied(value: object) -> None:
    assert permission_denied(value)


@pytest.mark.parametrize("value", [True, "1", None, "unknown"])
def test_vendor_permission_other_values_are_not_denied(value: object) -> None:
    assert not permission_denied(value)


@pytest.mark.asyncio
async def test_plan_freezes_stable_account_without_writing(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)

    document = await flow.plan(73882, "songmd")
    plan = BugAssignmentPlan.model_validate(document)

    assert gateway.writes == 0
    assert plan.payload.assigned_to == "songmd"
    assert plan.before.assigned_to == "alice"
    assert plan.before.unchanged_fields["title"] == "示例 Bug"


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["assignee", "title"])
async def test_apply_rejects_changed_frozen_target_before_post(tmp_path, change):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(73882, "songmd")
    if change == "assignee":
        gateway.assigned_to = "bob"
    else:
        gateway.title = "并发修改后的标题"

    with pytest.raises(CommandError) as raised:
        await flow.apply(plan)

    assert raised.value.code == "PRECONDITION_FAILED"
    assert gateway.writes == 0


@pytest.mark.asyncio
async def test_apply_verifies_target_field_and_journals_success(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(73882, "songmd")

    record = await flow.apply(plan)

    assert record["state"] == OperationState.VERIFIED
    assert gateway.assigned_to == "songmd"
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_apply_rejects_unapproved_field_change_after_post(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(73882, "songmd")
    original_assign = gateway.assign_bug

    async def assign_and_change_title(bug_id: int, assigned_to: str):
        result = await original_assign(bug_id, assigned_to)
        gateway.title = "被副作用改变"
        return result

    gateway.assign_bug = assign_and_change_title

    with pytest.raises(CommandError) as raised:
        await flow.apply(plan)

    assert raised.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert gateway.writes == 1

    with pytest.raises(CommandError) as repeated:
        await flow.apply(plan)
    assert repeated.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_timeout_is_recovered_by_readback_without_retry(tmp_path):
    gateway = Gateway(timeout=True)
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(73882, "songmd")

    record = await flow.apply(plan)

    assert record["state"] == OperationState.VERIFIED
    assert gateway.assigned_to == "songmd"
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_failed_readback_marks_unknown_and_never_reposts(tmp_path):
    gateway = Gateway(fail_read=True)
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(73882, "songmd")

    with pytest.raises(CommandError) as raised:
        await flow.apply(plan)
    assert raised.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert gateway.writes == 1

    with pytest.raises(CommandError) as repeated:
        await flow.apply(plan)
    assert repeated.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert gateway.writes == 1
