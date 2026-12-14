"""Stable task categories and operation identifiers."""

from enum import StrEnum


class TaskStatus(StrEnum):
    WAIT = "wait"
    DOING = "doing"
    PAUSE = "pause"
    DONE = "done"
    CLOSED = "closed"
    CANCEL = "cancel"


class TaskOperation(StrEnum):
    LIST = "task.list"
    SHOW = "task.show"
    INSPECT = "task.inspect"
    EDIT = "task.edit"


class TaskError(StrEnum):
    SCOPE_REQUIRED = "SCOPE_REQUIRED"
    EMPTY_EDIT = "EMPTY_EDIT"
    UNSUPPORTED_TASK = "UNSUPPORTED_TASK"
    UNSUPPORTED_OPERATION = "UNSUPPORTED_OPERATION"
    IDENTITY_REQUIRED = "IDENTITY_REQUIRED"
    INVALID_QUERY = "INVALID_QUERY"
    PROJECT_MISMATCH = "TASK_PROJECT_MISMATCH"
    PAGINATION_STALLED = "PAGINATION_STALLED"
    READ_LIMIT_EXCEEDED = "READ_LIMIT_EXCEEDED"
