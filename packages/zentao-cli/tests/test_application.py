from __future__ import annotations

from typing import Any

import httpx
import pytest

from zentao_cli.application import ZentaoApplication
from zentao_cli.domain import BackendCapabilities, CommandError
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.resolution import ResolutionWorkflow
from zentao_cli.modules.bugs.resolution_models import Resolution, ResolveIntent, ResolveMode
from zentao_cli.modules.bugs.service import BugQueryService


def _detail(
    *,
    status: str = "active",
    resolution: str = "",
    resolved_history: bool = True,
    resolved_comment: str = "修复完成",
) -> Any:
    bug = {
        "id": "70455",
        "title": "统计结果错误",
        "status": status,
        "resolution": resolution,
        "resolvedBuild": "trunk" if status == "resolved" else "",
        "assignedTo": "alice",
        "project": "494",
        "product": "62",
    }
    actions = {}
    if status == "resolved" and resolved_history:
        actions = {
            "9": {
                "id": "9",
                "actor": "alice",
                "action": "resolved",
                "date": "2026-08-14 12:00:00",
                "comment": resolved_comment,
                "history": [],
            }
        }
    return build_bug_detail(
        {
            "title": f"BUG #70455 {bug['title']}",
            "bug": bug,
            "users": {"alice": "爱丽丝"},
            "builds": {"trunk": "trunk", "42": "v42"},
            "actions": actions,
        }
    )


class FakeGateway:
    backend_name = "legacy"
    capabilities = BackendCapabilities(
        identity=True,
        catalog=True,
        bug_read=True,
        file_read=True,
        bug_workflow=True,
        raw_read=True,
    )

    def __init__(
        self,
        details: list[Any] | None = None,
        *,
        timeout: bool = False,
        readback_error: bool = False,
    ) -> None:
        self.details = details or []
        self.me_result: Any = None
        self.timeout = timeout
        self.readback_error = readback_error
        self.reads = 0
        self.writes: list[tuple[int, dict[str, str]]] = []

    async def me(self) -> Any:
        from zentao_cli.domain import IdentitySummary

        raw = self.me_result["user"]
        return IdentitySummary(
            id=int(raw["id"]), account=raw["account"], display_name=raw["realname"]
        )

    async def bug(self, bug_id: int) -> Any:
        assert bug_id == 70455
        self.reads += 1
        if self.readback_error and self.reads > 1:
            raise httpx.ReadTimeout("simulated readback timeout")
        return self.details.pop(0) if len(self.details) > 1 else self.details[0]

    async def resolve_bug(self, bug_id: int, payload: dict[str, str]) -> dict[str, Any]:
        self.writes.append((bug_id, payload))
        if self.timeout:
            raise httpx.ReadTimeout("simulated")
        return {"status": "success"}


def _intent(mode: ResolveMode, *, confirm: int | None = None) -> ResolveIntent:
    return ResolveIntent(
        bug_id=70455,
        mode=mode,
        resolution=Resolution.FIXED,
        build="trunk",
        assigned_to="alice",
        comment="修复完成",
        confirm=confirm,
    )


@pytest.mark.asyncio
async def test_inspect_and_plan_never_write() -> None:
    gateway = FakeGateway([_detail(), _detail()])
    application = ResolutionWorkflow(gateway)

    inspected = await application.execute(ResolveIntent(bug_id=70455, mode=ResolveMode.INSPECT))
    planned = await application.execute(_intent(ResolveMode.PLAN))

    assert inspected["status"] == "active"
    assert inspected["allowed_builds"] == [
        {
            "id": "trunk",
            "name": "trunk",
            "project_id": 494,
            "product_id": 62,
        },
        {"id": "42", "name": "v42", "project_id": 494, "product_id": 62},
    ]
    assert planned["plan"]["payload"]["resolvedBuild"] == "trunk"
    assert planned["plan"]["payload"]["comment"] == "修复完成"


@pytest.mark.asyncio
async def test_identity_is_a_strict_whitelist_projection() -> None:
    gateway = FakeGateway()
    gateway.me_result = {
        "user": {
            "id": "7",
            "account": "tester",
            "realname": "测试用户",
            "password": "hash-value",
            "ip": "192.0.2.1",
            "email": "tester@example.test",
        }
    }

    identity = await ZentaoApplication(
        gateway,
        BugQueryService(gateway),
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    ).identity()

    assert identity.model_dump(mode="json") == {
        "id": 7,
        "account": "tester",
        "display_name": "测试用户",
    }


@pytest.mark.asyncio
async def test_plan_resolves_build_display_name_and_exposes_canonical_reference() -> None:
    gateway = FakeGateway([_detail()])
    application = ResolutionWorkflow(gateway)

    planned = await application.execute(
        ResolveIntent(
            bug_id=70455,
            mode=ResolveMode.PLAN,
            resolution=Resolution.FIXED,
            build="v42",
        )
    )

    assert planned["plan"]["payload"]["resolvedBuild"] == "42"
    assert planned["plan"]["build"] == {
        "id": "42",
        "name": "v42",
        "project_id": 494,
        "product_id": 62,
        "input": "v42",
    }
    assert gateway.writes == []


@pytest.mark.asyncio
async def test_apply_posts_whitelist_plan_and_requires_verified_history() -> None:
    gateway = FakeGateway([_detail(), _detail(status="resolved", resolution="fixed")])
    application = ResolutionWorkflow(gateway)

    result = await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert result["verified"] is True
    assert result["idempotent"] is False
    assert gateway.writes == [
        (
            70455,
            {
                "resolution": "fixed",
                "resolvedBuild": "trunk",
                "assignedTo": "alice",
                "comment": "修复完成",
            },
        )
    ]


@pytest.mark.asyncio
async def test_apply_rejects_mojibake_comment_during_readback() -> None:
    gateway = FakeGateway(
        [
            _detail(),
            _detail(
                status="resolved",
                resolution="fixed",
                resolved_comment="淇瀹屾垚",
            ),
        ]
    )
    application = ResolutionWorkflow(gateway)

    with pytest.raises(CommandError) as raised:
        await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert raised.value.code == "WRITE_VERIFICATION_FAILED"
    assert gateway.writes[0][1]["comment"] == "修复完成"


async def test_apply_does_not_accept_an_old_resolution_action_as_new_evidence() -> None:
    after = _detail(status="resolved", resolution="fixed")
    before = _detail().model_copy(update={"actions": after.actions})
    gateway = FakeGateway([before, after])
    with pytest.raises(CommandError) as raised:
        await ResolutionWorkflow(gateway).execute(_intent(ResolveMode.APPLY, confirm=70455))
    assert raised.value.code == "WRITE_VERIFICATION_FAILED"
    assert len(gateway.writes) == 1


@pytest.mark.asyncio
async def test_apply_timeout_reads_before_deciding_and_never_reposts() -> None:
    gateway = FakeGateway([_detail(), _detail(status="resolved", resolution="fixed")], timeout=True)
    application = ResolutionWorkflow(gateway)

    result = await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert result["verified"] is True
    assert result["recovered_after_transport_error"] is True
    assert len(gateway.writes) == 1


@pytest.mark.asyncio
async def test_apply_rejects_status_conflict_before_write() -> None:
    gateway = FakeGateway([_detail(status="closed")])
    application = ResolutionWorkflow(gateway)

    with pytest.raises(CommandError) as raised:
        await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert raised.value.code == "STATUS_CONFLICT"
    assert gateway.writes == []


@pytest.mark.asyncio
async def test_idempotent_resolution_still_requires_resolved_history() -> None:
    gateway = FakeGateway([_detail(status="resolved", resolution="fixed", resolved_history=False)])
    application = ResolutionWorkflow(gateway)

    with pytest.raises(CommandError) as raised:
        await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert raised.value.code == "WRITE_VERIFICATION_FAILED"
    assert gateway.writes == []


@pytest.mark.asyncio
@pytest.mark.parametrize("post_timeout", [False, True])
async def test_apply_readback_failure_is_never_reported_as_retryable(
    post_timeout: bool,
) -> None:
    gateway = FakeGateway([_detail()], timeout=post_timeout, readback_error=True)
    application = ResolutionWorkflow(gateway)

    with pytest.raises(CommandError) as raised:
        await application.execute(_intent(ResolveMode.APPLY, confirm=70455))

    assert raised.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert raised.value.retryable is False
    assert len(gateway.writes) == 1
