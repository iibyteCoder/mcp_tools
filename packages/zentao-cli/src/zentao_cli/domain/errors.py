"""Stable failures shared by use cases and presentation."""

from __future__ import annotations

from enum import IntEnum, StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ExitCode(IntEnum):
    """The only process exit statuses a failed command may produce."""

    GENERAL = 1
    CONFIGURATION = 2
    AUTHENTICATION = 3
    API = 4
    EXPORT = 5


class ErrorCode(StrEnum):
    """Every stable agent-facing error code the CLI can emit."""

    # Frozen-plan and operation lifecycle contract.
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

    # Exception-to-command-error mapping owned by presentation/errors.py.
    OPERATION_BUSY = "OPERATION_BUSY"
    INVALID_INPUT = "INVALID_INPUT"
    CONFIGURATION_ERROR = "CONFIGURATION_ERROR"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    AUTHENTICATION_ERROR = "AUTHENTICATION_ERROR"
    API_ERROR = "API_ERROR"
    EXPORT_ERROR = "EXPORT_ERROR"
    NETWORK_TIMEOUT = "NETWORK_TIMEOUT"
    NETWORK_ERROR = "NETWORK_ERROR"
    ZENTAO_ERROR = "ZENTAO_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    USAGE_ERROR = "USAGE_ERROR"

    # Validation codes raised by more than one module; owned here so each value
    # has exactly one definition.
    INVALID_COMMENT = "INVALID_COMMENT"
    INVALID_COMMENT_TARGET = "INVALID_COMMENT_TARGET"
    INVALID_EVIDENCE = "INVALID_EVIDENCE"
    INVALID_UPLOAD = "INVALID_UPLOAD"
    BUILD_SCOPE_REQUIRED = "BUILD_SCOPE_REQUIRED"
    BUILD_AMBIGUOUS = "BUILD_AMBIGUOUS"
    BUILD_NOT_ALLOWED = "BUILD_NOT_ALLOWED"
    BUILD_REQUIRED = "BUILD_REQUIRED"
    DUPLICATE_BUG_REQUIRED = "DUPLICATE_BUG_REQUIRED"
    WRITE_FIELD_NOT_ALLOWED = "WRITE_FIELD_NOT_ALLOWED"
    JSON_POINTER_NOT_FOUND = "JSON_POINTER_NOT_FOUND"
    OUTPUT_TOO_LARGE = "OUTPUT_TOO_LARGE"


class ErrorPayload(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    code: str
    message: str
    retryable: bool = False
    details: dict[str, Any] = Field(default_factory=dict)


class CommandError(Exception):
    """Expected failure with a stable agent-facing recovery contract."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
        exit_code: int = ExitCode.GENERAL,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable
        self.details = details or {}
        self.exit_code = exit_code

    def payload(self) -> ErrorPayload:
        return ErrorPayload(
            code=self.code,
            message=self.message,
            retryable=self.retryable,
            details=self.details,
        )


class ZentaoError(Exception):
    """Base failure produced below the application seam."""

    exit_code = ExitCode.GENERAL


class ConfigurationError(ZentaoError):
    exit_code = ExitCode.CONFIGURATION


class AuthenticationError(ZentaoError):
    exit_code = ExitCode.AUTHENTICATION


class SessionExpiredError(AuthenticationError):
    """The server rejected an established authentication session."""


class ApiError(ZentaoError):
    exit_code = ExitCode.API


class VendorRejectedError(ApiError):
    """The vendor explicitly refused the write in an HTTP 200 failure envelope.

    A definite rejection, unlike a timeout: the operation is journaled as
    rejected and must neither be verified as applied nor resent.
    """


class ExportError(ZentaoError):
    exit_code = ExitCode.EXPORT


__all__ = [
    "ApiError",
    "AuthenticationError",
    "CommandError",
    "ConfigurationError",
    "ErrorCode",
    "ErrorPayload",
    "ExitCode",
    "ExportError",
    "SessionExpiredError",
    "VendorRejectedError",
    "ZentaoError",
]
