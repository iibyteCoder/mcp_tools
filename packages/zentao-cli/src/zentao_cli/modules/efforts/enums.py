"""Stable effort operation identifiers."""

from enum import StrEnum


class EffortOperation(StrEnum):
    LIST = "effort.list"
    ADD = "effort.add"
    EDIT_OWN = "effort.edit-own"


class EffortError(StrEnum):
    READ_LIMIT_EXCEEDED = "READ_LIMIT_EXCEEDED"
    TARGET_MISMATCH = "TARGET_MISMATCH"
    DUPLICATE_RECORD = "DUPLICATE_RECORD"
    NOT_OWN_EFFORT = "NOT_OWN_EFFORT"
