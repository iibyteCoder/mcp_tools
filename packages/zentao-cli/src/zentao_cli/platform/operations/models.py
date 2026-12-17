"""Shared execution vocabulary and the persisted journal boundary."""

from enum import StrEnum
from typing import NotRequired, TypeAlias, TypedDict, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject


class OperationState(StrEnum):
    PLANNED = "planned"
    RUNNING = "running"
    SENDING = "sending"
    VERIFIED = "verified"
    REJECTED = "rejected"
    PARTIALLY_APPLIED = "partially_applied"
    UNKNOWN = "unknown"


class StepState(StrEnum):
    PLANNED = "planned"
    SENDING = "sending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class StepKind(StrEnum):
    SUBMIT = "submit"
    UPLOAD = "upload"


class RecoveryAction(StrEnum):
    VERIFY = "verify"


class PlanIdentity(BaseModel):
    """Common routing fields; the resource handler validates its complete plan."""

    model_config = ConfigDict(extra="ignore")
    operation_id: UUID
    operation: str = Field(min_length=1)
    scope: str = Field(min_length=1)


# Compatibility re-export: the operation lifecycle codes now have their single
# definition in zentao_cli.domain.errors.ErrorCode. Kept for one release so
# existing imports keep resolving to the same objects.
OperationError = ErrorCode


class JournalStepRecord(TypedDict):
    state: StepState
    result: NotRequired[JsonObject | None]


class UploadedFileRecord(TypedDict):
    id: int
    extension: NotRequired[str]
    url: NotRequired[str]


class UploadedFile(BaseModel):
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, JsonValue] = Field(init=False)
    id: int = Field(gt=0)
    extension: str = ""
    url: str = ""

    def serialized(self) -> UploadedFileRecord:
        return cast(UploadedFileRecord, self.model_dump(mode="python", exclude_unset=True))


class JournalRecord(TypedDict):
    """Persisted journal core plus the resource recovery facts it may carry.

    Every recovery fact is `NotRequired`: journals written before the fact
    existed must stay readable and round-trip unchanged.
    """

    operation_id: str
    operation: str
    scope: str
    plan: JsonObject
    plan_digest: str
    state: OperationState
    steps: dict[str, JournalStepRecord]
    before_action_ids: NotRequired[list[int]]
    uploaded: NotRequired[list[UploadedFileRecord]]
    # bug.create recovery facts: the pre-existing Bug whose title stopped the
    # write, and the id the server returned before the first read-back.
    existing_bug_id: NotRequired[int]
    created_bug_id: NotRequired[int]


def require_current_schema(record: JournalRecord) -> None:
    """Reject pre-v3 journals before any read-back or resend.

    Every plan frozen by the current release carries `schema_version`; a record
    without it was written by 2.2 and is explicitly unsupported. All write
    modules call this one guard so `ops verify`/`ops resume` report the same code.
    """

    if "schema_version" not in record["plan"]:
        raise CommandError(
            OperationError.UNSUPPORTED_RECORD,
            "旧版操作记录不支持核验，请用当前版本重新生成计划",
            details={"operation_id": record["operation_id"]},
        )


OperationResult: TypeAlias = JsonObject | JournalRecord


class JournalStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state: StepState
    result: dict[str, JsonValue] | None = None


class OperationJournal(BaseModel):
    # Resource-specific recovery facts from v2.2 remain readable and round-trip intact.
    model_config = ConfigDict(extra="allow")
    __pydantic_extra__: dict[str, JsonValue] = Field(init=False)

    operation_id: str
    operation: str
    scope: str
    plan: dict[str, JsonValue]
    plan_digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    state: OperationState
    steps: dict[str, JournalStep]
    before_action_ids: list[int] = Field(default_factory=list)
    uploaded: list[UploadedFile] = Field(default_factory=list)

    @field_validator("operation_id")
    @classmethod
    def canonical_identifier(cls, value: str) -> str:
        return str(UUID(value))

    def serialized(self) -> JournalRecord:
        """Opaque plan payload is decoded by its registered business handler."""
        return cast(JournalRecord, self.model_dump(mode="python", exclude_unset=True))
