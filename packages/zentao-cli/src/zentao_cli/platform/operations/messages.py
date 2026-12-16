"""User-facing validation messages duplicated by more than one module.

Each message keeps the exact wording callers already receive, so moving it here
never changes observable output. Only messages that at least two modules raise
are collected; a message owned by one module stays next to its raise site.
"""

from __future__ import annotations

from typing import Final

TARGET_CHANGED: Final = "目标已在冻结计划后发生变化，请重新生成计划"
"""The frozen precondition no longer matches the target; the caller must re-plan."""

AT_LEAST_ONE_FIELD: Final = "At least one editable field is required"
"""An edit or comment mutation carried no field the vendor can update."""

UNSUPPORTED_BACKEND: Final = "Unsupported resource backend"
"""A resolved connection is neither the Legacy nor the REST v1 adapter."""

__all__ = ["AT_LEAST_ONE_FIELD", "TARGET_CHANGED", "UNSUPPORTED_BACKEND"]
