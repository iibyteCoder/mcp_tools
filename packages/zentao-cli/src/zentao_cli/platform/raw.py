"""Safe, bounded views over unmodeled vendor JSON."""

from __future__ import annotations

import json
from importlib import import_module
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject, parse_json_value
from zentao_cli.security import sanitize_external

_jsonpointer = import_module("jsonpointer")

RawView = Literal["summary", "full"]


class RawResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vendor: JsonValue


def _summary(value: JsonValue) -> JsonObject:
    if isinstance(value, dict):
        keys: list[JsonValue] = [key for key in sorted(value)]
        return {"type": "object", "count": len(value), "keys": keys}
    if isinstance(value, list):
        return {"type": "array", "count": len(value)}
    return {"type": type(value).__name__}


def _encoded_size(value: JsonValue) -> int:
    return len(
        json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
    )


def shape_raw(
    value: JsonValue,
    *,
    view: RawView,
    pointers: tuple[str, ...] = (),
    max_bytes: int | None = None,
) -> RawResult:
    """Sanitize then summarize, project, or return one vendor payload."""

    safe = parse_json_value(sanitize_external(value))
    if pointers:
        projected: JsonObject = {}
        for pointer in pointers:
            try:
                projected[pointer] = parse_json_value(_jsonpointer.resolve_pointer(safe, pointer))
            except _jsonpointer.JsonPointerException as error:
                raise CommandError(
                    ErrorCode.JSON_POINTER_NOT_FOUND,
                    "Raw 投影路径不存在",
                    details={"pointer": pointer},
                ) from error
        return RawResult(vendor=projected)
    if view == "summary":
        return RawResult(vendor=_summary(safe))
    size = _encoded_size(safe)
    if max_bytes is not None and size > max_bytes:
        keys = sorted(map(str, safe)) if isinstance(safe, dict) else []
        raise CommandError(
            ErrorCode.OUTPUT_TOO_LARGE,
            "Raw 结果超过 stdout 限制；请使用 --select 或 --output",
            details={"bytes": size, "max_bytes": max_bytes, "keys": keys},
        )
    return RawResult(vendor=safe)


__all__ = ["RawResult", "RawView", "shape_raw"]
