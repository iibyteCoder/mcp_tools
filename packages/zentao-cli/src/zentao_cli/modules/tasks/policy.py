"""Task edit eligibility shared by inspection and plan creation."""

from .enums import TaskStatus
from .models import TaskPrecondition


def edit_rejection(before: TaskPrecondition) -> str | None:
    if before.multiple or before.task.parent_id != 0:
        return "Only single-person root tasks support edits"
    if before.task.status not in {TaskStatus.WAIT, TaskStatus.DOING, TaskStatus.PAUSE}:
        return "Edit requires an open task"
    return None
