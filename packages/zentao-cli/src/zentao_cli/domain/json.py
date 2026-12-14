"""Validated JSON boundaries; business code retains resource-specific models."""

from typing import TypeAlias

from pydantic import JsonValue, TypeAdapter

JsonObject: TypeAlias = dict[str, JsonValue]
_OBJECT_ADAPTER: TypeAdapter[JsonObject] = TypeAdapter(JsonObject)
_VALUE_ADAPTER: TypeAdapter[JsonValue] = TypeAdapter(JsonValue)


def parse_json_object(value: object) -> JsonObject:
    return _OBJECT_ADAPTER.validate_python(value)


def parse_json_value(value: object) -> JsonValue:
    return _VALUE_ADAPTER.validate_python(value)
