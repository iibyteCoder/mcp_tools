"""Resolution inspect/plan/apply through the single frozen-plan pipeline.

The read-only inspect branch lives on ``BugResolutionService`` itself and every
write test here drives the shared ``OperationPipeline``.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest

from zentao_cli.application import ZentaoApplication
from zentao_cli.domain import BackendCapabilities, CommandError
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.resolution import BugResolutionService
from zentao_cli.modules.bugs.resolution_models import Resolution, ResolveIntent, ResolveMode
from zentao_cli.modules.bugs.service import BugQueryService
from zentao_cli.platform.operations.store import OperationStore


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
        fail_read_after: int | None = None,
    ) -> None:
        self.details = details or []
        self.me_result: Any = {"user": {"id": "9", "account": "alice", "realname": "爱丽丝"}}
        self.timeout = timeout
        self.fail_read_after = fail_read_after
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
        if self.fail_read_after is not None and self.reads > self.fail_read_after:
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


def _service(tmp_path, gateway: FakeGateway) -> BugResolutionService:
    return BugResolutionService(gateway, OperationStore(tmp_path, "s"))


def _write_reads(before: Any, after: Any) -> list[Any]:
    """plan + precondition + prepare all read 'before'; readback then sees 'after'."""

    return [before, before, before, after]


@pytest.mark.asyncio
async def test_inspect_and_plan_never_write(tmp_path) -> None:
    gateway = FakeGateway([_detail(), _detail()])
    service = _service(tmp_path, gateway)

    inspected = await service.inspect(70455)
    planned = await service.plan(_intent(ResolveMode.PLAN))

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
    assert gateway.writes == []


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
        None,
    ).identity()

    assert identity.model_dump(mode="json") == {
        "id": 7,
        "account": "tester",
        "display_name": "测试用户",
    }


@pytest.mark.asyncio
async def test_plan_resolves_build_display_name_and_exposes_canonical_reference(
    tmp_path,
) -> None:
    gateway = FakeGateway([_detail()])
    service = _service(tmp_path, gateway)

    planned = await service.plan(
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
async def test_apply_posts_whitelist_plan_and_requires_verified_history(
    tmp_path,
) -> None:
    gateway = FakeGateway(_write_reads(_detail(), _detail(status="resolved", resolution="fixed")))
    service = _service(tmp_path, gateway)

    plan = await service.plan(_intent(ResolveMode.PLAN))
    result = await service.apply(plan)

    assert result["verified"] is True
    assert result["recovered_after_transport_error"] is False
    assert result["action_id"] == 9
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
async def test_apply_rejects_mojibake_comment_during_readback(tmp_path) -> None:
    gateway = FakeGateway(
        _write_reads(
            _detail(),
            _detail(
                status="resolved",
                resolution="fixed",
                resolved_comment="淇瀹屾垚",
            ),
        )
    )
    service = _service(tmp_path, gateway)

    plan = await service.plan(_intent(ResolveMode.PLAN))
    with pytest.raises(CommandError) as raised:
        await service.apply(plan)

    assert raised.value.code == "WRITE_VERIFICATION_FAILED"
    assert gateway.writes[0][1]["comment"] == "修复完成"


async def test_apply_does_not_accept_an_old_resolution_action_as_new_evidence(
    tmp_path,
) -> None:
    after = _detail(status="resolved", resolution="fixed")
    before = _detail().model_copy(update={"actions": after.actions})
    gateway = FakeGateway(_write_reads(before, after))
    service = _service(tmp_path, gateway)

    plan = await service.plan(_intent(ResolveMode.PLAN))
    with pytest.raises(CommandError) as raised:
        await service.apply(plan)
    assert raised.value.code == "WRITE_VERIFICATION_FAILED"
    assert len(gateway.writes) == 1


@pytest.mark.asyncio
async def test_apply_timeout_reads_before_deciding_and_never_reposts(tmp_path) -> None:
    gateway = FakeGateway(
        _write_reads(_detail(), _detail(status="resolved", resolution="fixed")),
        timeout=True,
    )
    service = _service(tmp_path, gateway)

    plan = await service.plan(_intent(ResolveMode.PLAN))
    result = await service.apply(plan)

    assert result["verified"] is True
    assert result["recovered_after_transport_error"] is True
    assert len(gateway.writes) == 1


@pytest.mark.asyncio
async def test_apply_rejects_status_conflict_before_write(tmp_path) -> None:
    gateway = FakeGateway([_detail(status="closed")])
    service = _service(tmp_path, gateway)

    with pytest.raises(CommandError) as raised:
        await service.plan(_intent(ResolveMode.PLAN))

    assert raised.value.code == "STATUS_CONFLICT"
    assert gateway.writes == []


@pytest.mark.asyncio
async def test_resolved_bug_cannot_be_planned_again_and_never_writes(tmp_path) -> None:
    # U9: the old idempotent short-circuit was dead code; the pipeline owns the semantics.
    gateway = FakeGateway([_detail(status="resolved", resolution="fixed", resolved_history=False)])
    service = _service(tmp_path, gateway)

    with pytest.raises(CommandError) as raised:
        await service.plan(_intent(ResolveMode.PLAN))

    assert raised.value.code == "STATUS_CONFLICT"
    assert gateway.writes == []
    assert gateway.reads == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("post_timeout", [False, True])
async def test_apply_readback_failure_is_never_reported_as_retryable(
    tmp_path, post_timeout: bool
) -> None:
    gateway = FakeGateway([_detail()], timeout=post_timeout, fail_read_after=3)
    service = _service(tmp_path, gateway)

    plan = await service.plan(_intent(ResolveMode.PLAN))
    with pytest.raises(CommandError) as raised:
        await service.apply(plan)

    assert raised.value.code == "WRITE_OUTCOME_UNKNOWN"
    assert raised.value.retryable is False
    assert len(gateway.writes) == 1
