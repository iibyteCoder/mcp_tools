"""Shared write-once, read-back and journal semantics for business operations."""

from __future__ import annotations

from collections.abc import Awaitable, Callable

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ExitCode, VendorRejectedError
from zentao_cli.domain.json import JsonObject
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationState,
    RecoveryAction,
    StepKind,
    StepState,
)
from zentao_cli.platform.operations.store import OperationStore


class MutationCoordinator:
    def __init__(self, store: OperationStore | None = None) -> None:
        self.store = store

    async def execute(
        self,
        *,
        write: Callable[[], Awaitable[object]],
        verify: Callable[[], Awaitable[JsonObject | None]],
        record: JournalRecord | None = None,
        step: str = StepKind.SUBMIT,
    ) -> JsonObject:
        existing_step = record["steps"].get(step) if record is not None else None
        if (
            record is not None
            and existing_step is not None
            and existing_step["state"]
            in {
                StepState.SENDING,
                StepState.UNKNOWN,
                StepState.CONFIRMED,
            }
        ):
            return await self.verify(verify, record, step)
        self._save(record, step, StepState.SENDING)
        error_type = None
        try:
            await write()
        except VendorRejectedError as error:
            # An explicit vendor refusal is a definite outcome: no read-back and
            # no resend. The journal keeps the rejection so ops verify agrees.
            self._save(record, step, StepState.REJECTED)
            raise CommandError(
                OperationError.API_ERROR,
                f"禅道拒绝本次写入：{error}",
                exit_code=ExitCode.API,
                details={
                    "operation_id": record["operation_id"] if record else None,
                    "error_type": type(error).__name__,
                    "recovery": "plan",
                    "retry_safe": False,
                },
            ) from None
        except Exception as error:
            # A malformed success response or HTTP 5xx is as uncertain as a timeout.
            error_type = type(error).__name__
        try:
            result = await verify()
        except Exception as error:
            self._save(record, step, StepState.UNKNOWN)
            raise CommandError(
                OperationError.OUTCOME_UNKNOWN,
                "写入已尝试，回读失败；不得自动重发",
                details=self._details(record, type(error).__name__),
            ) from None
        if result is None:
            self._save(record, step, StepState.UNKNOWN)
            code = (
                OperationError.OUTCOME_UNKNOWN if error_type else OperationError.VERIFICATION_FAILED
            )
            raise CommandError(
                code,
                "回读未证明本次操作完整生效；不得自动重发",
                details=self._details(record, error_type),
            )
        self._save(record, step, StepState.CONFIRMED, result)
        return {**result, "verified": True, "recovered_after_transport_error": bool(error_type)}

    async def verify(
        self,
        reader: Callable[[], Awaitable[JsonObject | None]],
        record: JournalRecord,
        step: str = StepKind.SUBMIT,
    ) -> JsonObject:
        try:
            result = await reader()
        except Exception:
            result = None
        if result is None:
            self._save(record, step, StepState.UNKNOWN)
            raise CommandError(
                OperationError.OUTCOME_UNKNOWN,
                "尚不能验证此操作；未重发任何写请求",
                details=self._details(record, None),
            )
        self._save(record, step, StepState.CONFIRMED, result)
        return {**result, "verified": True}

    def _save(
        self,
        record: JournalRecord | None,
        step: str,
        state: StepState,
        result: JsonObject | None = None,
    ) -> None:
        if record is not None:
            record["steps"][step] = {"state": state, "result": result}
            record["state"] = (
                OperationState.VERIFIED
                if state is StepState.CONFIRMED
                else OperationState(state.value)
            )
            if self.store:
                self.store.save(record)

    @staticmethod
    def _details(record: JournalRecord | None, error_type: str | None) -> JsonObject:
        return {
            "operation_id": record["operation_id"] if record else None,
            "error_type": error_type,
            "recovery": RecoveryAction.VERIFY,
            "retry_safe": False,
        }
