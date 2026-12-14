"""Stable Bug field projections shared by mutation workflows."""

from __future__ import annotations

from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.enums import BugVendorField
from zentao_cli.modules.bugs.models import BugDetail

_VOLATILE_FIELDS = frozenset(
    field.value
    for field in (
        BugVendorField.FILES,
        BugVendorField.LAST_EDITED_BY,
        BugVendorField.LAST_EDITED_DATE,
    )
)


def business_fields(detail: BugDetail) -> JsonObject:
    """Return fields whose changes can invalidate a frozen Bug mutation."""

    return {
        key: value
        for key, value in parse_json_object(detail.fields).items()
        if key not in _VOLATILE_FIELDS
    }


__all__ = ["business_fields"]
