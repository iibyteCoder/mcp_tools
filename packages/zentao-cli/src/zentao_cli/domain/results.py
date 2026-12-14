"""Canonical command response models."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .errors import CommandError, ErrorPayload


class ResponseMeta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    profile: str | None = None
    backend: str | None = None


class CommandResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)

    schema_: Literal["zentao-cli.response/v2"] = Field(
        default="zentao-cli.response/v2", alias="schema", serialization_alias="schema"
    )
    ok: bool
    command: str
    data: object = None
    error: ErrorPayload | None = None
    meta: ResponseMeta = Field(default_factory=ResponseMeta)

    def model_dump(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        kwargs.setdefault("by_alias", True)
        return super().model_dump(*args, **kwargs)

    @classmethod
    def success(
        cls,
        command: str,
        data: object,
        *,
        profile: str | None = None,
        backend: str | None = None,
    ) -> CommandResult:
        # Serialize at the response boundary so nested nullable business fields
        # remain present when the outer envelope omits its own optional fields.
        payload = (
            data.model_dump(mode="json", by_alias=True) if isinstance(data, BaseModel) else data
        )
        return cls(
            ok=True,
            command=command,
            data=payload,
            meta=ResponseMeta(profile=profile, backend=backend),
        )

    @classmethod
    def failure(
        cls,
        command: str,
        error: CommandError | ErrorPayload,
        *,
        profile: str | None = None,
        backend: str | None = None,
    ) -> CommandResult:
        payload = error.payload() if isinstance(error, CommandError) else error
        return cls(
            ok=False,
            command=command,
            error=payload,
            meta=ResponseMeta(profile=profile, backend=backend),
        )


__all__ = ["CommandResult", "ResponseMeta"]
