from typing import Any

import httpx
import pytest

from zentao_cli.domain import BackendCapabilities, CommandError, IdentitySummary
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.resolution import BugResolutionService
from zentao_cli.modules.bugs.resolution_models import ResolveIntent
from zentao_cli.platform.operations.store import OperationStore


class Gateway:
    backend_name = "legacy"
    capabilities = BackendCapabilities(bug_workflow=True)

    def __init__(self):
        self.writes = 0
        self.title = "Bug"

    async def me(self):
        return IdentitySummary(account="alice", display_name="Alice")

    async def bug(self, bug_id):
        return build_bug_detail(
            {
                "bug": {
                    "id": bug_id,
                    "title": self.title,
                    "status": "resolved" if self.writes else "active",
                    "resolution": "fixed" if self.writes else "",
                    "resolvedBuild": "trunk" if self.writes else "",
                },
                "actions": {
                    "91": {"id": 91, "actor": "alice", "action": "resolved", "comment": "修复"}
                }
                if self.writes
                else {},
            }
        )

    async def resolve_bug(self, bug_id: int, payload: Any):
        assert payload["comment"] == "修复"
        self.writes += 1
        raise httpx.ReadTimeout("unknown transport outcome")


async def test_frozen_resolve_plan_recovers_timeout_without_duplicate_write(tmp_path):
    gateway = Gateway()
    handler = BugResolutionService(gateway, OperationStore(tmp_path, "s"))
    plan = await handler.plan(
        ResolveIntent(bug_id=7, mode="plan", resolution="fixed", build="trunk", comment="修复")
    )
    assert gateway.writes == 0
    assert (await handler.apply(plan))["verified"] is True
    assert (await handler.apply(plan))["verified"] is True
    assert gateway.writes == 1


async def test_frozen_resolve_rejects_stale_and_foreign_plan(tmp_path):
    gateway = Gateway()
    handler = BugResolutionService(gateway, OperationStore(tmp_path, "s"))
    plan = await handler.plan(
        ResolveIntent(bug_id=7, mode="plan", resolution="fixed", build="trunk", comment="修复")
    )
    with pytest.raises(CommandError) as foreign:
        await handler.apply({**plan, "scope": "another"})
    assert foreign.value.code == "OPERATION_SCOPE_MISMATCH"
    gateway.title = "Someone edited this"
    with pytest.raises(CommandError) as stale:
        await handler.apply(plan)
    assert stale.value.code == "PLAN_STALE"
    assert gateway.writes == 0


@pytest.mark.parametrize("submitted", [True, False])
async def test_old_resolution_recovery_rejects_wrong_target_or_unsubmitted_record(
    tmp_path, submitted
):
    from uuid import uuid4

    from zentao_cli.modules.bugs.resolution import ResolutionWorkflow
    from zentao_cli.modules.bugs.resolution_models import build_resolve_plan

    class WrongTargetGateway(Gateway):
        async def bug(self, bug_id):
            return await super().bug(999)

    gateway = WrongTargetGateway() if submitted else Gateway()
    gateway.writes = 1
    store = OperationStore(tmp_path, "s")
    intent = ResolveIntent(
        bug_id=7, mode="apply", resolution="fixed", build="trunk", comment="修复", confirm=7
    )
    payload = build_resolve_plan(intent)
    record = store.create(
        str(uuid4()),
        "bug.resolve",
        {
            "intent": intent.model_dump(mode="json"),
            "plan": payload.model_dump(mode="json"),
            "before_action_ids": [],
            "actor": "alice",
        },
    )
    if submitted:
        record["steps"] = {"submit": {"state": "unknown"}}
        record["state"] = "unknown"
        store.save(record)
    with pytest.raises(CommandError) as raised:
        await ResolutionWorkflow(gateway, store).verify_record(record)
    assert raised.value.code == (
        "WRITE_OUTCOME_UNKNOWN" if submitted else "OPERATION_NOT_SUBMITTED"
    )
    assert gateway.writes == 1
