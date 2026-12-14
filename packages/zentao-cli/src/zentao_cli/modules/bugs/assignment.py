"""Verified single-Bug assignment using a stable ZenTao account."""

from __future__ import annotations

from uuid import uuid4

from zentao_cli.domain import BackendName, CommandError
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.enums import BugOperation, BugVendorField
from zentao_cli.modules.bugs.field_snapshots import business_fields
from zentao_cli.modules.bugs.models import BugDetail
from zentao_cli.modules.bugs.mutation_models import (
    BugAssignmentInput,
    BugAssignmentPlan,
    BugAssignmentPrecondition,
)
from zentao_cli.modules.bugs.permissions import permission_denied
from zentao_cli.modules.bugs.ports import BugPort
from zentao_cli.platform.operations.models import JournalRecord, OperationError
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.workflow import MutationWorkflow


def build_assignment_precondition(detail: BugDetail) -> BugAssignmentPrecondition:
    fields = business_fields(detail)
    fields.pop(BugVendorField.ASSIGNED_TO.value, None)
    fields.pop(BugVendorField.ASSIGNED_DATE.value, None)
    assigned = detail.lifecycle.assigned_to
    return BugAssignmentPrecondition(
        bug_id=detail.id,
        assigned_to=assigned.account if assigned else "",
        unchanged_fields=fields,
    )


class BugAssignmentService:
    operation = BugOperation.ASSIGN

    def __init__(self, port: BugPort, store: OperationStore) -> None:
        self.port = port
        self.store = store
        self.mutation = MutationWorkflow[
            BugAssignmentPlan, BugAssignmentPrecondition
        ](
            self.operation,
            store,
            self._actor,
            self.snapshot,
            self.send,
            self.matches,
            BugAssignmentPlan,
        )

    def _supported(self) -> None:
        if self.port.backend_name != BackendName.LEGACY:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前后端不支持 Bug 指派",
                details={"backend": self.port.backend_name, "capability": self.operation},
            )

    async def _actor(self) -> str:
        actor = (await self.port.me()).account
        if not actor:
            raise CommandError(OperationError.IDENTITY_UNVERIFIED, "无法确认操作账号")
        return actor

    async def snapshot(self, bug_id: int) -> BugAssignmentPrecondition:
        self._supported()
        detail = await self.port.bug(bug_id)
        if detail.id != bug_id:
            raise CommandError(OperationError.TARGET_MISMATCH, "服务端返回了其他 Bug")
        assignment_denied = permission_denied(
            detail.raw.get(BugVendorField.CAN_ASSIGN.value)
        )
        edit_denied = permission_denied(
            detail.raw.get(BugVendorField.CAN_EDIT.value)
        )
        if assignment_denied or edit_denied:
            raise CommandError(
                OperationError.PERMISSION_DENIED,
                "当前账号没有指派该 Bug 的权限",
            )
        return build_assignment_precondition(detail)

    async def plan(self, bug_id: int, assigned_to: str) -> JsonObject:
        self._supported()
        target = BugAssignmentInput(assigned_to=assigned_to)
        before = await self.snapshot(bug_id)
        plan = BugAssignmentPlan(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=await self._actor(),
            target_id=bug_id,
            before=before,
            payload=target,
        )
        return self.mutation.freeze(plan)

    async def send(self, plan: BugAssignmentPlan) -> None:
        await self.port.assign_bug(plan.target_id, plan.payload.assigned_to)

    async def matches(self, plan: BugAssignmentPlan) -> bool:
        current = await self.snapshot(plan.target_id)
        return (
            current.bug_id == plan.before.bug_id
            and current.assigned_to == plan.payload.assigned_to
            and current.unchanged_fields == plan.before.unchanged_fields
        )

    async def apply(self, plan: JsonObject) -> JournalRecord:
        self._supported()
        typed = BugAssignmentPlan.model_validate(plan)
        return await self.mutation.apply(typed, serialized=plan)

    async def verify(self, record: JournalRecord) -> JournalRecord:
        self._supported()
        return await self.mutation.verify(record)

    async def resume(self, record: JournalRecord) -> JournalRecord:
        self._supported()
        return await self.mutation.resume(record)


__all__ = ["BugAssignmentService"]
