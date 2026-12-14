"""Typed frozen-plan orchestration; the coordinator owns write/read-back mechanics."""

from collections.abc import Awaitable, Callable
from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, Field

from zentao_cli.domain import CommandError
from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations.coordinator import MutationCoordinator
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationState,
)
from zentao_cli.platform.operations.store import OperationStore

PreconditionT = TypeVar("PreconditionT", bound=BaseModel, covariant=True)


class MutationPlan(DomainModel, Generic[PreconditionT]):
    operation: str
    operation_id: UUID
    scope: str
    actor: str = Field(min_length=1)
    target_id: int = Field(gt=0)
    before: PreconditionT


PlanT = TypeVar("PlanT", bound=MutationPlan[BaseModel])


class MutationWorkflow(Generic[PlanT, PreconditionT]):
    def __init__(
        self,
        operation: str,
        store: OperationStore,
        actor: Callable[[], Awaitable[str]],
        snapshot: Callable[[int], Awaitable[PreconditionT]],
        send: Callable[[PlanT], Awaitable[None]],
        matches: Callable[[PlanT], Awaitable[bool]],
        plan_type: type[PlanT],
    ) -> None:
        self.operation, self.store = operation, store
        self.actor, self.snapshot, self.send, self.matches = actor, snapshot, send, matches
        self.plan_type = plan_type
        self.coordinator = MutationCoordinator(store)

    def freeze(self, plan: PlanT) -> JsonObject:
        document = parse_json_object(plan.model_dump(mode="json"))
        with self.store.lock(str(plan.operation_id)):
            self.store.create(str(plan.operation_id), self.operation, document)
        return document

    async def apply(self, plan: PlanT, *, serialized: JsonObject | None = None) -> JournalRecord:
        # Preserve the exact original JSON for the digest: model defaults and
        # enum/number parsing must never rewrite a previously frozen plan.
        if serialized is not None and self.plan_type.model_validate(serialized) != plan:
            raise CommandError(OperationError.INPUT_CHANGED, "Typed plan differs from frozen input")
        if plan.scope != self.store.scope or plan.actor != await self.actor():
            raise CommandError(OperationError.SCOPE_MISMATCH, "Plan identity does not match")
        if plan.operation != self.operation:
            raise CommandError(OperationError.INVALID_PLAN, "Plan operation does not match handler")
        operation_id = str(plan.operation_id)
        with self.store.lock(operation_id):
            record = self.store.read(operation_id)
            if (
                record is None
                or content_digest(
                    serialized
                    if serialized is not None
                    else parse_json_object(plan.model_dump(mode="json"))
                )
                != record["plan_digest"]
            ):
                raise CommandError(
                    OperationError.INPUT_CHANGED, "Apply requires the original locally frozen plan"
                )
            if record["state"] != OperationState.PLANNED:
                return await self._verify_record(record)
            if await self.snapshot(plan.target_id) != plan.before:
                raise CommandError(
                    OperationError.PRECONDITION_FAILED, "Target changed after planning"
                )

            async def write() -> None:
                await self.send(plan)

            async def read() -> JsonObject | None:
                return {} if await self.matches(plan) else None

            try:
                await self.coordinator.execute(write=write, verify=read, record=record)
            except CommandError as error:
                if error.code == OperationError.VERIFICATION_FAILED:
                    raise CommandError(
                        OperationError.OUTCOME_UNKNOWN, error.message, details=error.details
                    ) from None
                raise
            return record

    async def verify(self, record: JournalRecord) -> JournalRecord:
        with self.store.lock(record["operation_id"]):
            current = self.store.read(record["operation_id"])
            if current is None:
                raise CommandError(OperationError.NOT_FOUND, "Operation journal is missing")
            return await self._verify_record(current)

    async def _verify_record(self, record: JournalRecord) -> JournalRecord:
        if record["state"] == OperationState.PLANNED:
            raise CommandError(
                OperationError.NOT_SUBMITTED, "Planned operation has not been submitted"
            )
        plan = self.plan_type.model_validate(record["plan"])

        async def read() -> JsonObject | None:
            return {} if await self.matches(plan) else None

        await self.coordinator.verify(read, record)
        return record

    async def resume(self, record: JournalRecord) -> JournalRecord:
        return await self.apply(
            self.plan_type.model_validate(record["plan"]), serialized=record["plan"]
        )
