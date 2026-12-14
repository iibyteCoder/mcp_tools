"""Complete inspect/plan/apply workflow behind one application interface."""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import nullcontext
from typing import Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from zentao_cli.domain import BackendCapabilities, CommandError, IdentitySummary
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.enums import BugActionType, BugOperation
from zentao_cli.modules.bugs.models import BugDetail, BugStatus
from zentao_cli.modules.bugs.resolution_models import (
    ResolveIntent,
    ResolveMode,
    ResolvePlan,
    build_resolve_plan,
)
from zentao_cli.modules.bugs.resolution_policy import (
    allowed_builds,
    has_resolution_action,
    matches_resolution,
    resolution_facts,
    resolution_permission_denied,
)
from zentao_cli.platform.operations.coordinator import MutationCoordinator
from zentao_cli.platform.operations.models import JournalRecord, OperationError, StepKind
from zentao_cli.platform.operations.store import OperationStore


class LegacyResolutionRecord(BaseModel):
    """Validated v2.2 recovery payload; retained for existing journals only."""

    model_config = ConfigDict(extra="forbid")
    intent: ResolveIntent
    plan: ResolvePlan
    before_action_ids: list[int]
    actor: str | None = None


class ResolutionGateway(Protocol):
    @property
    def backend_name(self) -> str: ...

    @property
    def capabilities(self) -> BackendCapabilities: ...

    async def bug(self, bug_id: int) -> BugDetail: ...
    async def me(self) -> IdentitySummary: ...
    async def resolve_bug(self, bug_id: int, payload: Mapping[str, str]) -> JsonObject: ...


class ResolutionWorkflow:
    """Own every workflow invariant so no caller can assemble a partial write flow."""

    def __init__(self, gateway: ResolutionGateway, store: OperationStore | None = None) -> None:
        self._gateway = gateway
        self._store = store
        self._coordinator = MutationCoordinator(store)

    async def execute(self, intent: ResolveIntent) -> JsonObject:
        before = await self._gateway.bug(intent.bug_id)
        facts = resolution_facts(before)
        facts["capabilities"] = {"bug_workflow": self._gateway.capabilities.bug_workflow}
        if intent.mode is ResolveMode.INSPECT:
            return facts
        plan = build_resolve_plan(intent, allowed_builds=allowed_builds(before))
        if not self._gateway.capabilities.bug_workflow:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前后端不支持解决 Bug",
                details={
                    "backend": self._gateway.backend_name,
                    "capability": "bug_workflow",
                },
            )
        selected_build_id = plan.build.id if plan.build else None
        if matches_resolution(before, intent, selected_build_id):
            if intent.mode is ResolveMode.APPLY and not has_resolution_action(
                before, intent.comment
            ):
                raise CommandError(
                    OperationError.VERIFICATION_FAILED,
                    "Bug 字段已匹配目标，但 Resolved 历史或备注不匹配，不能视为已验证结果",
                    details={"bug_id": intent.bug_id},
                )
            return {
                "plan": parse_json_object(plan.model_dump(mode="json")),
                "idempotent": True,
                "verified": True,
            }
        if before.status != BugStatus.ACTIVE:
            raise CommandError(
                "STATUS_CONFLICT",
                "只有 active Bug 可以执行此解决计划",
                details={"status": before.status},
            )
        if resolution_permission_denied(before):
            raise CommandError("PERMISSION_DENIED", "当前用户没有解决该 Bug 的权限")
        if intent.mode is ResolveMode.PLAN:
            return {"before": facts, "plan": parse_json_object(plan.model_dump(mode="json"))}
        old_ids = [action.id for action in before.actions if action.id is not None]
        stored_plan: JsonObject = {
            "intent": parse_json_object(intent.model_dump(mode="json")),
            "plan": parse_json_object(plan.model_dump(mode="json")),
            "before_action_ids": [identifier for identifier in old_ids],
        }
        actor = (await self._gateway.me()).account if self._store else None
        stored_plan["actor"] = actor
        record = (
            self._store.create(str(uuid4()), BugOperation.RESOLVE, stored_plan)
            if self._store
            else None
        )

        async def verify() -> JsonObject | None:
            after = await self._gateway.bug(intent.bug_id)
            new_history = any(
                action.id is not None
                and action.id not in old_ids
                and action.action.casefold() == BugActionType.RESOLVED
                and (actor is None or action.actor.account == actor)
                and (not intent.comment or action.comment_text == intent.comment)
                for action in after.actions
            )
            if not matches_resolution(after, intent, selected_build_id) or not new_history:
                return None
            return {
                "plan": parse_json_object(plan.model_dump(mode="json")),
                "after": resolution_facts(after),
                "idempotent": False,
                "operation_id": record["operation_id"] if record else None,
            }

        with self._store.lock(record["operation_id"]) if self._store and record else nullcontext():
            return await self._coordinator.execute(
                write=lambda: self._gateway.resolve_bug(intent.bug_id, plan.payload),
                verify=verify,
                record=record,
            )

    async def verify_record(self, record: JournalRecord) -> JsonObject:
        if self._store is None:
            raise CommandError(OperationError.NOT_FOUND, "未配置操作记录")
        with self._store.lock(record["operation_id"]):
            current = self._store.read(record["operation_id"])
            if current is None:
                raise CommandError(OperationError.NOT_FOUND, "操作记录不存在")
            if StepKind.SUBMIT not in current["steps"]:
                raise CommandError(OperationError.NOT_SUBMITTED, "该计划尚未提交")
            legacy = LegacyResolutionRecord.model_validate(current["plan"])
            intent = legacy.intent
            payload = legacy.plan.payload
            old_ids = legacy.before_action_ids

            async def verify() -> JsonObject | None:
                after = await self._gateway.bug(intent.bug_id)
                if not matches_resolution(after, intent, payload.get("resolvedBuild")):
                    return None
                if not any(
                    a.id is not None
                    and a.id not in old_ids
                    and a.action.casefold() == BugActionType.RESOLVED
                    and (legacy.actor is None or a.actor.account == legacy.actor)
                    and (not intent.comment or a.comment_text == intent.comment)
                    for a in after.actions
                ):
                    return None
                return {"operation_id": current["operation_id"], "after": resolution_facts(after)}

            return await self._coordinator.verify(verify, current)


__all__ = ["ResolutionGateway", "ResolutionWorkflow"]
