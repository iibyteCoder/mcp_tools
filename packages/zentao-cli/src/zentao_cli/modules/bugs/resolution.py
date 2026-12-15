"""Bug resolution: read-only inspection plus the frozen-plan write path."""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import JsonValue

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject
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
    matches_resolution,
    resolution_facts,
    resolution_permission_denied,
)
from zentao_cli.platform.operations.models import JournalRecord, OperationError
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.workflow import OperationPipeline, OperationPlan


class FrozenResolution(OperationPlan):
    """Current journal schema: one frozen resolve intent plus its plan."""

    schema_version: Literal["zentao-cli.resolve-plan/v1"] = "zentao-cli.resolve-plan/v1"
    operation: Literal[BugOperation.RESOLVE] = BugOperation.RESOLVE
    intent: ResolveIntent
    plan: ResolvePlan
    before_fields: dict[str, JsonValue]
    before_action_ids: tuple[int, ...]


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
        """Read-only facts for the resolve form; never touches the write pipeline."""

        before = await self.gateway.bug(bug_id)
        facts = resolution_facts(before)
        facts["capabilities"] = {"bug_workflow": self.gateway.capabilities.bug_workflow}
        return facts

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

    async def readback(self, plan: FrozenResolution, record: JournalRecord) -> JsonObject | None:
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
]
