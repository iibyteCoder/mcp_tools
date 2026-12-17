"""Shared vendor (ZenTao) payload helpers and backend-adapter selection.

Each module keeps its own error policy: ``records`` degrades unreadable
collections to an empty list (the read paths), ``required_records`` raises
``ApiError`` on a malformed collection (task reads treat it as a contract
violation), and ``integer`` coerces only the JSON scalar ids every module
already accepted.  ``resource_adapter`` holds the single backend-dispatch rule;
modules supply their own adapter classes so ``platform`` never imports adapters.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Generic, TypeVar, cast

from zentao_cli.domain import ApiError, ConfigurationError
from zentao_cli.domain.json import JsonObject
from zentao_cli.platform.operations.messages import UNSUPPORTED_BACKEND

_LegacyBackendT = TypeVar("_LegacyBackendT")
_RestBackendT = TypeVar("_RestBackendT")
_AdapterT = TypeVar("_AdapterT")


def records(value: object) -> list[Mapping[str, object]]:
    """Vendor collection of objects; mappings are read by value, others drop."""

    candidates: object = value
    if isinstance(candidates, Mapping):
        candidates = list(candidates.values())
    if not isinstance(candidates, list):
        return []
    return [item for item in candidates if isinstance(item, Mapping)]


def required_records(value: object, reason: str) -> list[JsonObject]:
    """Vendor collection that must be a list of objects; raise ``ApiError`` else."""

    candidates: object = value
    if isinstance(candidates, Mapping):
        candidates = list(candidates.values())
    if not isinstance(candidates, list):
        raise ApiError(reason)
    rows: list[JsonObject] = []
    for row in candidates:
        if not isinstance(row, dict):
            raise ApiError(reason)
        rows.append(cast(JsonObject, row))
    return rows


def integer(value: object) -> int | None:
    """Coerce a JSON scalar id the way every vendor mapper accepted it."""

    if isinstance(value, (str, int, float)) and value != "":
        try:
            return int(value)
        except (TypeError, ValueError):
            return None
    return None


@dataclass(frozen=True, slots=True)
class AdapterBinding(Generic[_LegacyBackendT, _RestBackendT, _AdapterT]):
    """One module's adapter pair, keyed by the runtime backend classes."""

    legacy_backend: type[_LegacyBackendT]
    legacy_factory: Callable[[_LegacyBackendT], _AdapterT]
    rest_backend: type[_RestBackendT]
    rest_factory: Callable[[_RestBackendT], _AdapterT]


def resource_adapter(
    backend: object,
    binding: AdapterBinding[_LegacyBackendT, _RestBackendT, _AdapterT],
) -> _AdapterT:
    """Select the module adapter for ``backend``; reject unknown backends."""

    legacy_backend = binding.legacy_backend
    rest_backend = binding.rest_backend
    if isinstance(backend, legacy_backend):
        return binding.legacy_factory(backend)
    if isinstance(backend, rest_backend):
        return binding.rest_factory(backend)
    raise ConfigurationError(UNSUPPORTED_BACKEND)


__all__ = [
    "AdapterBinding",
    "integer",
    "records",
    "required_records",
    "resource_adapter",
]
