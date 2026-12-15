"""Shared execution vocabulary and the persisted journal boundary."""

from enum import StrEnum
from typing import NotRequired, TypeAlias, cast
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator
from typing_extensions import TypedDict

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


class OperationError(StrEnum):
    NOT_FOUND = "OPERATION_NOT_FOUND"
    NOT_SUBMITTED = "OPERATION_NOT_SUBMITTED"
    SCOPE_MISMATCH = "OPERATION_SCOPE_MISMATCH"
    INPUT_CHANGED = "INPUT_CHANGED"
    INVALID_PLAN = "INVALID_PLAN"
    INVALID_RECORD = "INVALID_OPERATION_RECORD"
    CAPABILITY_UNAVAILABLE = "CAPABILITY_UNAVAILABLE"
    OUTCOME_UNKNOWN = "WRITE_OUTCOME_UNKNOWN"
    VERIFICATION_FAILED = "WRITE_VERIFICATION_FAILED"
    PRECONDITION_FAILED = "PRECONDITION_FAILED"
    IDENTITY_UNVERIFIED = "IDENTITY_UNVERIFIED"
    TARGET_MISMATCH = "TARGET_MISMATCH"
    PERMISSION_DENIED = "PERMISSION_DENIED"
    CONFIRMATION_MISMATCH = "CONFIRMATION_MISMATCH"
    PLAN_STALE = "PLAN_STALE"
    STATUS_CONFLICT = "STATUS_CONFLICT"
    WRITE_PARTIALLY_APPLIED = "WRITE_PARTIALLY_APPLIED"
    UNSUPPORTED_RECORD = "UNSUPPORTED_RECORD"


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
    operation_id: str
    operation: str
    scope: str
    plan: JsonObject
    plan_digest: str
    state: OperationState
    steps: dict[str, JournalStepRecord]
    before_action_ids: NotRequired[list[int]]
    uploaded: NotRequired[list[UploadedFileRecord]]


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
