"""Bug resolution: read-only inspection plus the frozen-plan write path."""

from __future__ import annotations

from contextlib import nullcontext
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, JsonValue

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.enums import BugActionType, BugOperation
from zentao_cli.modules.bugs.field_snapshots import business_fields
from zentao_cli.modules.bugs.models import BugStatus
from zentao_cli.modules.bugs.ports import BugWritePort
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
from zentao_cli.platform.operations.workflow import OperationPipeline, OperationPlan


class LegacyResolutionRecord(BaseModel):
    """Validated v2.2 recovery payload; retained for existing journals only."""

    model_config = ConfigDict(extra="forbid")
    intent: ResolveIntent
    plan: ResolvePlan
    before_action_ids: list[int]
    actor: str | None = None


class FrozenResolution(OperationPlan):
    """Current journal schema: one frozen resolve intent plus its plan."""

    schema_version: Literal["zentao-cli.resolve-plan/v1"] = "zentao-cli.resolve-plan/v1"
    operation: Literal[BugOperation.RESOLVE] = BugOperation.RESOLVE
    intent: ResolveIntent
    plan: ResolvePlan
    before_fields: dict[str, JsonValue]
    before_action_ids: tuple[int, ...]


class ResolutionWorkflow:
    """Stateless inspect/plan/apply path; the frozen pipeline owns journaled writes."""

    def __init__(self, gateway: BugWritePort, store: OperationStore | None = None) -> None:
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
                OperationError.STATUS_CONFLICT,
                "只有 active Bug 可以执行此解决计划",
                details={"status": before.status},
            )
        if resolution_permission_denied(before):
            raise CommandError(OperationError.PERMISSION_DENIED, "当前用户没有解决该 Bug 的权限")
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


class BugResolutionService:
    """Journaled Bug resolution over the shared pipeline."""

    operation = BugOperation.RESOLVE
    plan_type = FrozenResolution
    whole_state_readback = False

    def __init__(self, gateway: BugWritePort, store: OperationStore) -> None:
        self.gateway = gateway
        self.store = store
        self.pipeline = OperationPipeline(store)

    async def actor(self) -> str:
        return (await self.gateway.me()).account

    async def inspect(self, bug_id: int) -> JsonObject:
        return await ResolutionWorkflow(self.gateway).execute(
            ResolveIntent(bug_id=bug_id, mode=ResolveMode.INSPECT)
        )

    async def plan(self, intent: ResolveIntent) -> JsonObject:
        if intent.mode is not ResolveMode.PLAN:
            raise CommandError(OperationError.INVALID_PLAN, "冻结计划要求 plan 模式")
        if not self.gateway.capabilities.bug_workflow:
            raise CommandError(OperationError.CAPABILITY_UNAVAILABLE, "当前后端不支持解决 Bug")
        before = await self.gateway.bug(intent.bug_id)
        if before.id != intent.bug_id:
            raise CommandError(OperationError.TARGET_MISMATCH, "服务端返回其他 Bug")
        if before.status != BugStatus.ACTIVE:
            raise CommandError(OperationError.STATUS_CONFLICT, "只有 active Bug 可以生成解决计划")
        if resolution_permission_denied(before):
            raise CommandError(OperationError.PERMISSION_DENIED, "当前用户没有解决该 Bug 的权限")
        payload = build_resolve_plan(intent, allowed_builds=allowed_builds(before))
        actor = await self.actor()
        if not actor:
            raise CommandError(OperationError.IDENTITY_UNVERIFIED, "无法确认操作账号")
        frozen = FrozenResolution(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=actor,
            intent=intent,
            plan=payload,
            before_fields=business_fields(before),
            before_action_ids=tuple(
                action.id for action in before.actions if action.id is not None
            ),
        )
        return self.pipeline.freeze(frozen)

    async def precondition(self, plan: FrozenResolution) -> None:
        if not self.gateway.capabilities.bug_workflow:
            raise CommandError(OperationError.CAPABILITY_UNAVAILABLE, "当前后端不支持解决 Bug")
        before = await self.gateway.bug(plan.intent.bug_id)
        if before.id != plan.intent.bug_id or business_fields(before) != plan.before_fields:
            raise CommandError(OperationError.PLAN_STALE, "Bug 业务字段已变化，请重新生成计划")
        if resolution_permission_denied(before):
            raise CommandError(OperationError.PERMISSION_DENIED, "当前用户没有解决该 Bug 的权限")
        expected = build_resolve_plan(plan.intent, allowed_builds=allowed_builds(before))
        if expected != plan.plan or before.status != BugStatus.ACTIVE:
            raise CommandError(OperationError.PLAN_STALE, "解决参数或候选版本已变化")

    async def prepare(self, plan: FrozenResolution, record: JournalRecord) -> None:
        # Exclude others' actions created since the plan from write verification.
        before = await self.gateway.bug(plan.intent.bug_id)
        record["before_action_ids"] = [
            action.id for action in before.actions if action.id is not None
        ]
        self.store.save(record)

    async def send(self, plan: FrozenResolution, record: JournalRecord) -> None:
        await self.gateway.resolve_bug(plan.intent.bug_id, plan.plan.payload)

    async def readback(
        self, plan: FrozenResolution, record: JournalRecord
    ) -> JsonObject | None:
        after = await self.gateway.bug(plan.intent.bug_id)
        if after.id != plan.intent.bug_id or not matches_resolution(
            after, plan.intent, plan.plan.payload.get("resolvedBuild")
        ):
            return None
        old_ids = record.get("before_action_ids", list(plan.before_action_ids))
        matching = [
            action
            for action in after.actions
            if action.id is not None
            and action.id not in old_ids
            and action.action.casefold() == BugActionType.RESOLVED
            and action.actor.account == plan.actor
            and action.comment_text == plan.intent.comment
        ]
        if len(matching) != 1:
            return None
        return {
            "operation_id": str(plan.operation_id),
            "bug_id": after.id,
            "action_id": matching[0].id,
            "after": resolution_facts(after),
        }

    async def apply(self, plan: JsonObject) -> JsonObject:
        outcome = await self.pipeline.apply(self, FrozenResolution.model_validate(plan), plan)
        return outcome.result

    async def verify(self, record: JournalRecord) -> JsonObject:
        self._require_current_schema(record)
        return (await self.pipeline.verify(self, record)).result

    async def resume(self, record: JournalRecord) -> JsonObject:
        self._require_current_schema(record)
        return (await self.pipeline.resume(self, record)).result

    @staticmethod
    def _require_current_schema(record: JournalRecord) -> None:
        # v2.2 journals carry no schema_version and are explicitly unsupported.
        if "schema_version" not in record["plan"]:
            raise CommandError(
                OperationError.UNSUPPORTED_RECORD,
                "旧版操作记录不支持核验，请用当前版本重新生成计划",
                details={"operation_id": record["operation_id"]},
            )


__all__ = [
    "BugResolutionService",
    "FrozenResolution",
    "LegacyResolutionRecord",
    "ResolutionWorkflow",
]
