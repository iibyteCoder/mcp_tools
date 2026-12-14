"""Stable failures shared by use cases and presentation."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field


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
        exit_code: int = 1,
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

    exit_code = 1


class ConfigurationError(ZentaoError):
    exit_code = 2


class AuthenticationError(ZentaoError):
    exit_code = 3


class SessionExpiredError(AuthenticationError):
    """The server rejected an established authentication session."""


class ApiError(ZentaoError):
    exit_code = 4


class ExportError(ZentaoError):
    exit_code = 5


__all__ = [
    "ApiError",
    "AuthenticationError",
    "CommandError",
    "ConfigurationError",
    "ErrorPayload",
    "ExportError",
    "SessionExpiredError",
    "ZentaoError",
]
