"""The single frozen-plan pipeline every business write goes through.

A module only describes its own business semantics (identity, precondition,
optional preparation, the transport call and the read-back); plan typing,
journal handling, write-once execution and error mapping live here so no
resource can assemble a partial write flow.
"""

from __future__ import annotations

from typing import Generic, NamedTuple, Protocol, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

from zentao_cli.domain import CommandError
from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.platform.operations.coordinator import MutationCoordinator
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationState,
    StepKind,
)
from zentao_cli.platform.operations.store import OperationStore


class OperationPlan(DomainModel):
    """Frozen plan identity persisted in the local operation journal."""

    schema_version: str
    operation: str
    operation_id: UUID
    scope: str
    actor: str = Field(min_length=1)


PreconditionT = TypeVar("PreconditionT", bound=BaseModel, covariant=True)


class TargetedPlan(OperationPlan, Generic[PreconditionT]):
    """A plan bound to exactly one integer target and its frozen precondition."""

    target_id: int = Field(gt=0)
    before: PreconditionT


PlanT = TypeVar("PlanT", bound=OperationPlan)


class OperationModule(Protocol[PlanT]):
    """Business half of one write operation; the pipeline owns all transitions."""

    @property
    def operation(self) -> str | tuple[str, ...]: ...

    @property
    def plan_type(self) -> type[PlanT]: ...

    @property
    def whole_state_readback(self) -> bool:
        """Whether the read-back re-snapshots the whole target instead of one artifact.

        A whole-state read-back can still verify journals that predate
        submit-step recording, yet a mismatch may also come from a concurrent
        editor, so it reports an unknown outcome instead of a failed check.
        """

    async def actor(self) -> str: ...

    async def precondition(self, plan: PlanT) -> None: ...

    async def prepare(self, plan: PlanT, record: JournalRecord) -> None: ...

    async def send(self, plan: PlanT, record: JournalRecord) -> None: ...

    async def readback(self, plan: PlanT, record: JournalRecord) -> JsonObject | None: ...


class OperationOutcome(NamedTuple):
    """The persisted record plus the verified business result."""

    record: JournalRecord
    result: JsonObject


class OperationPipeline:
    """Freeze, execute once and verify persisted plans for any module."""

    def __init__(self, store: OperationStore) -> None:
        self.store = store
        self.coordinator = MutationCoordinator(store)

    def freeze(self, plan: OperationPlan) -> JsonObject:
        document = parse_json_object(plan.model_dump(mode="json"))
        with self.store.lock(str(plan.operation_id)):
            self.store.create(str(plan.operation_id), plan.operation, document)
        return document

    async def apply(
        self,
        module: OperationModule[PlanT],
        plan: PlanT,
        serialized: JsonObject | None = None,
    ) -> OperationOutcome:
        # Preserve the exact original JSON for the digest: model defaults and
        # enum/number parsing must never rewrite a previously frozen plan.
        document = (
            serialized
            if serialized is not None
            else parse_json_object(plan.model_dump(mode="json"))
        )
        if module.plan_type.model_validate(document) != plan:
            raise CommandError(OperationError.INPUT_CHANGED, "Typed plan differs from frozen input")
        if plan.scope != self.store.scope or plan.actor != await module.actor():
            raise CommandError(OperationError.SCOPE_MISMATCH, "Plan identity does not match")
        if plan.operation not in _operations(module):
            raise CommandError(OperationError.INVALID_PLAN, "Plan operation does not match handler")
        operation_id = str(plan.operation_id)
        with self.store.lock(operation_id):
            record = self.store.create(operation_id, plan.operation, document)
            if record["state"] != OperationState.PLANNED:
                return await self._verify(module, plan, record)
            await module.precondition(plan)
            await module.prepare(plan, record)
            return OperationOutcome(record, await self._execute(module, plan, record))

    async def verify(
        self, module: OperationModule[PlanT], record: JournalRecord
    ) -> OperationOutcome:
        with self.store.lock(record["operation_id"]):
            current = self.store.read(record["operation_id"])
            if current is None:
                raise CommandError(OperationError.NOT_FOUND, "操作记录不存在")
            plan = module.plan_type.model_validate(current["plan"])
            return await self._verify(module, plan, current)

    async def resume(
        self, module: OperationModule[PlanT], record: JournalRecord
    ) -> OperationOutcome:
        plan = module.plan_type.model_validate(record["plan"])
        return await self.apply(module, plan, record["plan"])

    async def _verify(
        self, module: OperationModule[PlanT], plan: PlanT, record: JournalRecord
    ) -> OperationOutcome:
        if record["state"] == OperationState.PLANNED:
            raise CommandError(OperationError.NOT_SUBMITTED, "该计划尚未提交")
        if record["state"] == OperationState.REJECTED:
            # The vendor refused the write; never read back over the rejection.
            raise CommandError(
                OperationError.PRECONDITION_FAILED,
                "该计划已被禅道拒绝、未写入；请重新生成计划",
                details={
                    "operation_id": record["operation_id"],
                    "state": OperationState.REJECTED,
                    "recovery": "plan",
                    "retry_safe": False,
                },
            )
        if StepKind.SUBMIT not in record["steps"] and not module.whole_state_readback:
            uploaded = record.get("uploaded", [])
            if uploaded:
                raise CommandError(
                    OperationError.OUTCOME_UNKNOWN,
                    "已上传的附件不能跨进程恢复；未提交备注，不能自动重传",
                    details={"operation_id": record["operation_id"], "uploaded": uploaded},
                )
            raise CommandError(OperationError.NOT_SUBMITTED, "该计划尚未提交")

        async def read() -> JsonObject | None:
            return await module.readback(plan, record)

        return OperationOutcome(record, await self.coordinator.verify(read, record))

    async def _execute(
        self, module: OperationModule[PlanT], plan: PlanT, record: JournalRecord
    ) -> JsonObject:
        async def write() -> None:
            await module.send(plan, record)

        async def read() -> JsonObject | None:
            return await module.readback(plan, record)

        try:
            return await self.coordinator.execute(write=write, verify=read, record=record)
        except CommandError as error:
            if error.code == OperationError.VERIFICATION_FAILED and module.whole_state_readback:
                raise CommandError(
                    OperationError.OUTCOME_UNKNOWN, error.message, details=error.details
                ) from None
            raise


def _operations(module: OperationModule[PlanT]) -> tuple[str, ...]:
    declared = module.operation
    return (declared,) if isinstance(declared, str) else tuple(declared)


__all__ = [
    "OperationModule",
    "OperationOutcome",
    "OperationPipeline",
    "OperationPlan",
    "TargetedPlan",
]
