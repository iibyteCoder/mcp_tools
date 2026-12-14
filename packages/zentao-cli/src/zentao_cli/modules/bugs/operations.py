"""Bug-specific handlers for the shared operation registry."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, JsonValue

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.comments import CommentWorkflow
from zentao_cli.modules.bugs.enums import BugActionType, BugOperation
from zentao_cli.modules.bugs.field_snapshots import business_fields
from zentao_cli.modules.bugs.models import BugStatus
from zentao_cli.modules.bugs.mutation_models import CommentPlan
from zentao_cli.modules.bugs.resolution import ResolutionGateway, ResolutionWorkflow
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
from zentao_cli.platform.operations import OperationRegistry
from zentao_cli.platform.operations.coordinator import MutationCoordinator
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationState,
    StepKind,
)
from zentao_cli.platform.operations.store import OperationStore

if TYPE_CHECKING:
    from .service import BugService


class FrozenResolution(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal["zentao-cli.resolve-plan/v1"] = "zentao-cli.resolve-plan/v1"
    operation: Literal[BugOperation.RESOLVE] = BugOperation.RESOLVE
    operation_id: UUID
    scope: str
    actor: str
    intent: ResolveIntent
    plan: ResolvePlan
    before_fields: dict[str, JsonValue]
    before_action_ids: tuple[int, ...]


class CommentHandler:
    def __init__(self, workflow: CommentWorkflow) -> None:
        self.workflow = workflow

    async def apply(self, plan: JsonObject) -> JsonObject:
        typed = CommentPlan.model_validate(plan)
        return await self.workflow.apply(typed, confirm=typed.bug_id)

    async def verify(self, record: JournalRecord) -> JsonObject:
        return await self.workflow.verify(record["operation_id"])

    async def resume(self, record: JournalRecord) -> JsonObject:
        return await self.apply(record["plan"])


class ResolveHandler:
    def __init__(self, gateway: ResolutionGateway, store: OperationStore) -> None:
        self.gateway = gateway
        self.store = store
        self.workflow = ResolutionWorkflow(gateway, store)
        self.coordinator = MutationCoordinator(store)

    async def plan(self, intent: ResolveIntent) -> JsonObject:
        if intent.mode is not ResolveMode.PLAN:
            raise CommandError(OperationError.INVALID_PLAN, "冻结计划要求 plan 模式")
        if not self.gateway.capabilities.bug_workflow:
            raise CommandError(OperationError.CAPABILITY_UNAVAILABLE, "当前后端不支持解决 Bug")
        before = await self.gateway.bug(intent.bug_id)
        if before.id != intent.bug_id:
            raise CommandError("TARGET_MISMATCH", "服务端返回其他 Bug")
        if before.status != BugStatus.ACTIVE:
            raise CommandError("STATUS_CONFLICT", "只有 active Bug 可以生成解决计划")
        if resolution_permission_denied(before):
            raise CommandError("PERMISSION_DENIED", "当前用户没有解决该 Bug 的权限")
        payload = build_resolve_plan(intent, allowed_builds=allowed_builds(before))
        actor = (await self.gateway.me()).account
        if not actor:
            raise CommandError("IDENTITY_UNVERIFIED", "无法确认操作账号")
        frozen = FrozenResolution(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=actor,
            intent=intent,
            plan=payload,
            before_fields=business_fields(before),
            before_action_ids=tuple(a.id for a in before.actions if a.id is not None),
        )
        result = parse_json_object(frozen.model_dump(mode="json"))
        with self.store.lock(str(frozen.operation_id)):
            self.store.create(str(frozen.operation_id), frozen.operation, result)
        return result

    async def apply(self, plan: JsonObject) -> JsonObject:
        frozen = FrozenResolution.model_validate(plan)
        if frozen.scope != self.store.scope or frozen.actor != (await self.gateway.me()).account:
            raise CommandError(OperationError.SCOPE_MISMATCH, "计划服务器或账号不匹配")
        if not self.gateway.capabilities.bug_workflow:
            raise CommandError(OperationError.CAPABILITY_UNAVAILABLE, "当前后端不支持解决 Bug")
        identifier = str(frozen.operation_id)
        with self.store.lock(identifier):
            record = self.store.create(identifier, frozen.operation, plan)
            if record["state"] != OperationState.PLANNED:
                return await self.coordinator.verify(
                    lambda: self._readback(frozen, record.get("before_action_ids")), record
                )
            before = await self.gateway.bug(frozen.intent.bug_id)
            if before.id != frozen.intent.bug_id or business_fields(before) != frozen.before_fields:
                raise CommandError("PLAN_STALE", "Bug 业务字段已变化，请重新生成计划")
            if resolution_permission_denied(before):
                raise CommandError("PERMISSION_DENIED", "当前用户没有解决该 Bug 的权限")
            expected = build_resolve_plan(frozen.intent, allowed_builds=allowed_builds(before))
            if expected != frozen.plan or before.status != BugStatus.ACTIVE:
                raise CommandError("PLAN_STALE", "解决参数或候选版本已变化")
            # Exclude others' actions created since the plan from write verification.
            record["before_action_ids"] = [a.id for a in before.actions if a.id is not None]
            self.store.save(record)
            return await self.coordinator.execute(
                write=lambda: self.gateway.resolve_bug(frozen.intent.bug_id, frozen.plan.payload),
                verify=lambda: self._readback(frozen, record["before_action_ids"]),
                record=record,
            )

    async def _readback(
        self, plan: FrozenResolution, before_ids: list[int] | None = None
    ) -> JsonObject | None:
        after = await self.gateway.bug(plan.intent.bug_id)
        if after.id != plan.intent.bug_id or not matches_resolution(
            after, plan.intent, plan.plan.payload.get("resolvedBuild")
        ):
            return None
        old_ids = before_ids if before_ids is not None else plan.before_action_ids
        matching = [
            a
            for a in after.actions
            if a.id is not None
            and a.id not in old_ids
            and a.action.casefold() == BugActionType.RESOLVED
            and a.actor.account == plan.actor
            and a.comment_text == plan.intent.comment
        ]
        if len(matching) != 1:
            return None
        return {
            "operation_id": str(plan.operation_id),
            "bug_id": after.id,
            "action_id": matching[0].id,
            "after": resolution_facts(after),
        }

    async def verify(self, record: JournalRecord) -> JsonObject:
        # The old v2.2 record carries no schema_version; it remains read-verifiable.
        if "schema_version" not in record["plan"]:
            return await self.workflow.verify_record(record)
        frozen = FrozenResolution.model_validate(record["plan"])
        with self.store.lock(record["operation_id"]):
            current = self.store.read(record["operation_id"])
            if current is None:
                raise CommandError(OperationError.NOT_FOUND, "操作记录不存在")
            if StepKind.SUBMIT not in current["steps"]:
                raise CommandError(OperationError.NOT_SUBMITTED, "该计划尚未提交")
            return await self.coordinator.verify(
                lambda: self._readback(frozen, current.get("before_action_ids")), current
            )

    async def resume(self, record: JournalRecord) -> JsonObject:
        if "schema_version" in record["plan"] and record["state"] == OperationState.PLANNED:
            return await self.apply(record["plan"])
        return await self.verify(record)


def register_bug_operations(
    bugs: BugService, store: OperationStore, registry: OperationRegistry
) -> None:
    comments = CommentHandler(bugs.comments)
    registry.register(BugOperation.COMMENT, comments)
    registry.register(BugOperation.COMMENT_EDIT, comments)
    registry.register(BugOperation.RESOLVE, ResolveHandler(bugs.gateway, store))
    registry.register(BugOperation.ASSIGN, bugs.assignment)
