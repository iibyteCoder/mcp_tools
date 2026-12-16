"""Stable task categories, write actions and vendor keys; wire values stay fixed."""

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
    FINISH = "task.finish"


class TaskWriteOutcome(StrEnum):
    """The only outcomes a task write can be verified into."""

    FINISHED = "finished"
    EDITED = "edited"
    ALREADY_SATISFIED = "already_satisfied"


class TaskActionType(StrEnum):
    """Vendor task-history action names used to prove a commented write."""

    EDITED = "edited"
    FINISHED = "finished"


class TaskWriteAction(StrEnum):
    """The two state-changing commands; any route is derived from these values."""

    EDIT = "edit"
    FINISH = "finish"

    @property
    def operation(self) -> TaskOperation:
        match self:
            case TaskWriteAction.EDIT:
                return TaskOperation.EDIT
            case TaskWriteAction.FINISH:
                return TaskOperation.FINISH

    @property
    def route_template(self) -> str:
        """The single source of write routes; no other layer repeats a literal."""
        return "task-{action}-{task_id}.json"

    def route(self, task_id: int) -> str:
        return self.route_template.format(action=self.value, task_id=task_id)

    @property
    def outcome(self) -> TaskWriteOutcome:
        match self:
            case TaskWriteAction.EDIT:
                return TaskWriteOutcome.EDITED
            case TaskWriteAction.FINISH:
                return TaskWriteOutcome.FINISHED

    @property
    def recorded_action(self) -> TaskActionType:
        """History row the read-back must find when the write carries a comment."""
        match self:
            case TaskWriteAction.EDIT:
                return TaskActionType.EDITED
            case TaskWriteAction.FINISH:
                return TaskActionType.FINISHED


class TaskField(StrEnum):
    """Patchable field ids: the only source of CLI names, keys and patch metadata."""

    NAME = "name"
    DESCRIPTION = "description"
    ASSIGNED_TO = "assigned-to"
    PRIORITY = "pri"
    ESTIMATE = "estimate"
    REMAINING = "remaining"
    REAL_STARTED = "real-started"
    DEADLINE = "deadline"

    @property
    def key(self) -> str:
        """Internal key used by the patch model, frozen plans and expectations."""
        return self.value.replace("-", "_")

    @property
    def option(self) -> str:
        """CLI option stem; the description is only accepted from a UTF-8 file."""
        return f"{self.value}-file" if self is TaskField.DESCRIPTION else self.value


class TaskVendorField(StrEnum):
    """ZenTao task form/document keys; the only source of vendor field literals."""

    NAME = "name"
    DESC = "desc"
    PROJECT = "project"
    MODULE = "module"
    STORY = "story"
    PARENT = "parent"
    TYPE = "type"
    PRI = "pri"
    STATUS = "status"
    ASSIGNED_TO = "assignedTo"
    ESTIMATE = "estimate"
    CONSUMED = "consumed"
    CURRENT_CONSUMED = "currentConsumed"
    LEFT = "left"
    EST_STARTED = "estStarted"
    REAL_STARTED = "realStarted"
    FINISHED_DATE = "finishedDate"
    DEADLINE = "deadline"
    LAST_EDITED_DATE = "lastEditedDate"
    COMMENT = "comment"


class TaskActionField(StrEnum):
    """ZenTao task-history row keys read back to prove the remark was recorded."""

    ID = "id"
    ACTOR = "actor"
    ACTION = "action"
    COMMENT = "comment"


class TaskError(StrEnum):
    SCOPE_REQUIRED = "SCOPE_REQUIRED"
    EMPTY_EDIT = "EMPTY_EDIT"
    UNSUPPORTED_TASK = "UNSUPPORTED_TASK"
    UNSUPPORTED_OPERATION = "UNSUPPORTED_OPERATION"
    IDENTITY_REQUIRED = "IDENTITY_REQUIRED"
    INVALID_QUERY = "INVALID_QUERY"
    PROJECT_MISMATCH = "TASK_PROJECT_MISMATCH"
    PAGINATION_STALLED = "PAGINATION_STALLED"
    # Namespaced per module, but the wire string is shared with efforts and
    # daily reports; keep all three identical.
    READ_LIMIT_EXCEEDED = "READ_LIMIT_EXCEEDED"
    TASK_WRITE_UNSUPPORTED = "TASK_WRITE_UNSUPPORTED"
    FIELD_NOT_ALLOWED = "FIELD_NOT_ALLOWED"
    COMMENT_REQUIRED = "COMMENT_REQUIRED"
