"""Stable effort operation identifiers."""

from enum import StrEnum

from zentao_cli.domain.errors import ErrorCode


class EffortOperation(StrEnum):
    LIST = "effort.list"
    ADD = "effort.add"
    EDIT_OWN = "effort.edit-own"


class EffortError(StrEnum):
    """Effort-specific codes; `READ_LIMIT_EXCEEDED` is also owned by tasks and
    daily, and all three must keep the identical wire string."""

    READ_LIMIT_EXCEEDED = "READ_LIMIT_EXCEEDED"
    # Shared code: one definition lives in ErrorCode.
    TARGET_MISMATCH = ErrorCode.TARGET_MISMATCH
    DUPLICATE_RECORD = "DUPLICATE_RECORD"
    NOT_OWN_EFFORT = "NOT_OWN_EFFORT"
