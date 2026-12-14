"""Dispatch persisted operations without depending on resource-specific plans."""

from __future__ import annotations

from typing import Protocol

from pydantic import ValidationError

from zentao_cli.domain.errors import CommandError
from zentao_cli.domain.json import JsonObject
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationResult,
    PlanIdentity,
)
from zentao_cli.platform.operations.store import OperationStore


class OperationHandler(Protocol):
    async def apply(self, plan: JsonObject) -> OperationResult: ...
    async def verify(self, record: JournalRecord) -> OperationResult: ...
    async def resume(self, record: JournalRecord) -> OperationResult: ...


class OperationRegistry:
    def __init__(self) -> None:
        self._handlers: dict[str, OperationHandler] = {}

    def register(self, operation: str, handler: OperationHandler) -> None:
        if operation in self._handlers:
            raise ValueError(f"Duplicate operation registration: {operation}")
        self._handlers[operation] = handler

    def handler(self, operation: str) -> OperationHandler:
        if operation not in self._handlers:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前 CLI 未注册此操作",
                details={"operation": operation},
            )
        return self._handlers[operation]

    @property
    def operations(self) -> tuple[str, ...]:
        return tuple(sorted(self._handlers))


class OperationService:
    def __init__(self, store: OperationStore, registry: OperationRegistry) -> None:
        self.store = store
        self.registry = registry

    async def show(self, operation_id: str) -> JournalRecord:
        record = self.store.read(operation_id)
        if record is None:
            raise CommandError(OperationError.NOT_FOUND, "未找到当前范围内的操作记录")
        return record

    async def apply(self, plan: JsonObject) -> OperationResult:
        handler = self.registry.handler(str(plan.get("operation", "")))
        try:
            identity = PlanIdentity.model_validate(plan)
        except ValidationError as error:
            raise CommandError(OperationError.INVALID_PLAN, "计划缺少有效身份或操作 ID") from error
        if identity.scope != self.store.scope:
            raise CommandError(OperationError.SCOPE_MISMATCH, "计划服务器或账号不匹配")
        identifier = str(identity.operation_id)
        existing = self.store.read(identifier)
        if existing is not None and (
            existing["operation"] != plan["operation"]
            or content_digest(plan) != existing["plan_digest"]
        ):
            raise CommandError(OperationError.INPUT_CHANGED, "同一操作 ID 的计划已变化")
        return await handler.apply(plan)

    async def verify(self, operation_id: str) -> OperationResult:
        record = await self.show(operation_id)
        return await self.registry.handler(record["operation"]).verify(record)

    async def resume(self, operation_id: str) -> OperationResult:
        record = await self.show(operation_id)
        return await self.registry.handler(record["operation"]).resume(record)
