"""Declarative field and action tables for task writes; pure data, no transport."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final, Protocol

from .enums import TaskField, TaskStatus, TaskVendorField, TaskWriteAction
from .models import TaskPrecondition
from .policy import expected_state
from .write_models import DATE_FORMAT, EMPTY_DATE, ZERO_HOURS, TaskWriteExpected, TaskWritePatch

PatchValue = str | int | Decimal | date

_HTML_TAG: Final = re.compile(r"<[^>]+>")
_HTML_ENTITIES: Final = (
    ("&nbsp;", " "),
    ("&lt;", "<"),
    ("&gt;", ">"),
    ("&amp;", "&"),
)


def squash_text(value: str) -> str:
    """Whitespace-insensitive text used for field and remark comparison."""
    return " ".join(value.split())


def hours_text(value: object) -> str:
    """Exact decimal hours without exponent notation or trailing zeros."""
    text = format(Decimal(str(value)), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def normalize_comment(comment: str | None) -> str | None:
    """Trim a remark to its meaningful text; blank means absent."""
    if comment is None:
        return None
    text = "\n".join(
        line.strip() for line in comment.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    ).strip()
    return text or None


def comment_matches(expected: str, actual: str) -> bool:
    """Remarks compare as visible text: the rich-text editor may wrap them in markup."""
    return _visible_text(expected) == _visible_text(actual)


def _visible_text(value: str) -> str:
    text = _HTML_TAG.sub("", value)
    for entity, replacement in _HTML_ENTITIES:
        text = text.replace(entity, replacement)
    return squash_text(normalize_comment(text) or "")


def _decimal_text(value: str) -> Decimal | None:
    try:
        return Decimal(value.strip())
    except (InvalidOperation, ValueError):
        return None


def _date_prefix(value: str) -> str:
    return value.strip()[:10]


class FieldKind(StrEnum):
    """Wire semantics of one patchable field: conversion and read-back comparison."""

    TEXT = "text"
    FILE = "file"
    PRIORITY = "priority"
    HOURS = "hours"
    DATE = "date"

    def wire(self, value: object) -> str:
        match self:
            case FieldKind.DATE:
                return value.strftime(DATE_FORMAT) if isinstance(value, date) else str(value)
            case FieldKind.HOURS:
                return hours_text(value)
            case FieldKind.TEXT | FieldKind.FILE | FieldKind.PRIORITY:
                return str(value)

    def matches(self, expected: object, actual: str) -> bool:
        match self:
            case FieldKind.DATE:
                return _date_prefix(actual) == _date_prefix(self.wire(expected))
            case FieldKind.HOURS:
                return _decimal_text(actual) == Decimal(self.wire(expected))
            case FieldKind.PRIORITY:
                return actual.strip() == self.wire(expected)
            case FieldKind.TEXT | FieldKind.FILE:
                return squash_text(actual) == squash_text(self.wire(expected))


@dataclass(frozen=True, slots=True)
class FieldSpec:
    """One patchable field: CLI name, vendor key, wire conversion and help text."""

    field: TaskField
    vendor: TaskVendorField
    kind: FieldKind
    help: str

    def wire(self, value: object) -> str:
        return self.kind.wire(value)

    def matches(self, expected: object, actual: str) -> bool:
        return self.kind.matches(expected, actual)


FIELD_SPECS: Final[tuple[FieldSpec, ...]] = (
    FieldSpec(TaskField.NAME, TaskVendorField.NAME, FieldKind.TEXT, "新的任务标题"),
    FieldSpec(
        TaskField.DESCRIPTION,
        TaskVendorField.DESC,
        FieldKind.FILE,
        "新的任务描述，从 UTF-8 文件读取",
    ),
    FieldSpec(TaskField.ASSIGNED_TO, TaskVendorField.ASSIGNED_TO, FieldKind.TEXT, "指派人账号"),
    FieldSpec(TaskField.PRIORITY, TaskVendorField.PRI, FieldKind.PRIORITY, "优先级 1-4"),
    FieldSpec(TaskField.ESTIMATE, TaskVendorField.ESTIMATE, FieldKind.HOURS, "预计工时（小时）"),
    FieldSpec(TaskField.REMAINING, TaskVendorField.LEFT, FieldKind.HOURS, "剩余工时（小时）"),
    FieldSpec(TaskField.REAL_STARTED, TaskVendorField.REAL_STARTED, FieldKind.DATE, "实际开始日期"),
    FieldSpec(TaskField.DEADLINE, TaskVendorField.DEADLINE, FieldKind.DATE, "截止日期"),
)

FIELD_BY_FIELD: Final[Mapping[TaskField, FieldSpec]] = {spec.field: spec for spec in FIELD_SPECS}

# The full editable form: a write posts every server value it read, so untouched
# fields survive instead of being cleared by the vendor form handler.
TASK_FORM_FIELDS: Final[tuple[TaskVendorField, ...]] = (
    TaskVendorField.NAME,
    TaskVendorField.DESC,
    TaskVendorField.PROJECT,
    TaskVendorField.MODULE,
    TaskVendorField.STORY,
    TaskVendorField.PARENT,
    TaskVendorField.TYPE,
    TaskVendorField.PRI,
    TaskVendorField.STATUS,
    TaskVendorField.ASSIGNED_TO,
    TaskVendorField.ESTIMATE,
    TaskVendorField.CONSUMED,
    TaskVendorField.LEFT,
    TaskVendorField.EST_STARTED,
    TaskVendorField.REAL_STARTED,
    TaskVendorField.FINISHED_DATE,
    TaskVendorField.DEADLINE,
    TaskVendorField.LAST_EDITED_DATE,
)

EMPTY_FORM_DATE: Final = EMPTY_DATE


def patch_entries(patch: TaskWritePatch) -> tuple[tuple[FieldSpec, object], ...]:
    """Only the fields a caller actually set, in declared order."""
    return tuple(
        (spec, getattr(patch, spec.field.key))
        for spec in FIELD_SPECS
        if getattr(patch, spec.field.key) is not None
    )


@dataclass(frozen=True, slots=True)
class TaskWriteRequest:
    """Typed inputs of one write before a plan exists."""

    action: TaskWriteAction
    patch: TaskWritePatch
    comment: str | None = None
    finished_date: date | None = None
    consumed_hours: Decimal | None = None


class ExpectationHook(Protocol):
    def __call__(
        self, before: TaskPrecondition, request: TaskWriteRequest
    ) -> TaskWriteExpected: ...


class SatisfactionHook(Protocol):
    """Return the current expected state when nothing needs writing, else None."""

    def __call__(
        self, before: TaskPrecondition, request: TaskWriteRequest
    ) -> TaskWriteExpected | None: ...


def date_or_none(value: str) -> date | None:
    """Parse a vendor date or date-time prefix; empty/zero dates mean absent."""
    text = _date_prefix(value)
    if not text or text == EMPTY_DATE:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def edit_expectation(before: TaskPrecondition, request: TaskWriteRequest) -> TaskWriteExpected:
    patch = request.patch
    status, remaining = expected_state(before.task, patch.remaining)
    return TaskWriteExpected(
        status=status,
        name=patch.name,
        description=patch.description,
        assigned_to=patch.assigned_to,
        pri=patch.pri,
        estimate=patch.estimate,
        remaining=remaining,
        real_started=patch.real_started,
        deadline=patch.deadline,
    )


def finish_expectation(before: TaskPrecondition, request: TaskWriteRequest) -> TaskWriteExpected:
    hours = ZERO_HOURS if request.consumed_hours is None else request.consumed_hours
    return TaskWriteExpected(
        status=TaskStatus.DONE,
        assigned_to=request.patch.assigned_to,
        consumed=before.task.consumed + hours,
        remaining=ZERO_HOURS,
        finished_date=request.finished_date,
    )


def edit_satisfaction(
    before: TaskPrecondition, request: TaskWriteRequest
) -> TaskWriteExpected | None:
    entries = patch_entries(request.patch)
    if not entries or request.comment is not None:
        return None
    if not all(
        spec.matches(value, before.form.get(spec.vendor.value, "")) for spec, value in entries
    ):
        return None
    return edit_expectation(before, request)


def finish_satisfaction(
    before: TaskPrecondition, request: TaskWriteRequest
) -> TaskWriteExpected | None:
    if before.task.status is not TaskStatus.DONE:
        return None
    return TaskWriteExpected(
        status=TaskStatus.DONE,
        consumed=before.task.consumed,
        remaining=before.task.remaining,
        finished_date=date_or_none(before.form.get(TaskVendorField.FINISHED_DATE.value, "")),
    )


@dataclass(frozen=True, slots=True)
class ActionSpec:
    """One declared write action: route, whitelist, form and verification hooks."""

    action: TaskWriteAction
    allowed_fields: frozenset[TaskField]
    requires_comment: bool
    form_fields: tuple[TaskVendorField, ...]
    fixed_fields: Mapping[TaskVendorField, str]
    expectation: ExpectationHook
    satisfaction: SatisfactionHook

    def allows(self, field: TaskField) -> bool:
        return field in self.allowed_fields


ACTION_SPECS: Final[Mapping[TaskWriteAction, ActionSpec]] = {
    TaskWriteAction.EDIT: ActionSpec(
        action=TaskWriteAction.EDIT,
        allowed_fields=frozenset(spec.field for spec in FIELD_SPECS),
        requires_comment=False,
        form_fields=TASK_FORM_FIELDS,
        fixed_fields={},
        expectation=edit_expectation,
        satisfaction=edit_satisfaction,
    ),
    TaskWriteAction.FINISH: ActionSpec(
        action=TaskWriteAction.FINISH,
        allowed_fields=frozenset({TaskField.ASSIGNED_TO}),
        requires_comment=True,
        form_fields=(TaskVendorField.ASSIGNED_TO, TaskVendorField.CONSUMED),
        fixed_fields={TaskVendorField.STATUS: TaskStatus.DONE.value},
        expectation=finish_expectation,
        satisfaction=finish_satisfaction,
    ),
}


def action_spec(action: TaskWriteAction) -> ActionSpec:
    return ACTION_SPECS[action]
