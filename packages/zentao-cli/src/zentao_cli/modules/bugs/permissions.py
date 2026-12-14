"""Permission flag normalization for vendor Bug payloads."""

from __future__ import annotations

from enum import StrEnum


class VendorPermissionValue(StrEnum):
    """String values emitted by ZenTao for disabled permissions."""

    ZERO = "0"
    FALSE = "false"


def permission_denied(value: object) -> bool:
    """Treat the supported boolean and string false values as denied."""

    if value is False:
        return True
    if not isinstance(value, str):
        return False
    try:
        VendorPermissionValue(value.casefold())
    except ValueError:
        return False
    return True


__all__ = ["VendorPermissionValue", "permission_denied"]
