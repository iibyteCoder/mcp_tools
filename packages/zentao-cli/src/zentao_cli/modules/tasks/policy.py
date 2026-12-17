"""Task write eligibility and Legacy state derivation shared by planning and verify."""

from decimal import Decimal
from typing import Final

from .enums import TaskStatus
from .models import Task, TaskPrecondition

OPEN_STATUSES: Final = frozenset({TaskStatus.WAIT, TaskStatus.DOING, TaskStatus.PAUSE})


def shape_rejection(before: TaskPrecondition) -> str | None:
    """Multi-person and sub-task targets are never written by this CLI."""
    if before.multiple or before.task.parent_id != 0:
        return "Only single-person root tasks support writes"
    return None


def status_rejection(before: TaskPrecondition) -> str | None:
    """A write changes an open task; closed/cancelled targets are terminal."""
    if before.task.status not in OPEN_STATUSES:
        return "Only an open task can be written"
    return None


def edit_rejection(before: TaskPrecondition) -> str | None:
    """Whether the task target can be edited: the same conditions as any write."""
    return shape_rejection(before) or status_rejection(before)


def expected_state(task: Task, remaining: Decimal | None) -> tuple[TaskStatus, Decimal]:
    """Derive the Legacy status and remaining hours an edit is expected to produce."""
    status = task.status
    effective_remaining = task.remaining if remaining is None else remaining
    if task.status == TaskStatus.WAIT:
        if task.consumed > 0 and effective_remaining > 0:
            status = TaskStatus.DOING
        elif task.consumed == 0 and effective_remaining == task.remaining and task.estimate > 0:
            effective_remaining = task.estimate
    return status, effective_remaining
