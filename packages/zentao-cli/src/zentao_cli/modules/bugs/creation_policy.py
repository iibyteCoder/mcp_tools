"""Pure Bug-creation rules: normalization, server validation, classification.

Nothing here performs I/O; the service feeds it server facts and gets either a
frozen payload/precondition or one of the three verifiable outcomes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from html import escape
from typing import Any, Final, TypeVar

from zentao_cli.domain import CommandError
from zentao_cli.modules.bugs.constants import (
    DEFAULT_BUG_BRANCH,
    DEFAULT_BUG_PRIORITY,
    DEFAULT_BUG_SEVERITY,
    DEFAULT_BUG_STATUS,
    DEFAULT_BUG_TYPE,
    MAX_CREATE_BUILDS,
    MAX_CREATE_KEYWORDS,
    MAX_CREATE_MAILTO,
    MAX_CREATE_STEPS_LENGTH,
    MAX_CREATE_TITLE_LENGTH,
)
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugCreateFieldMismatch,
    BugCreatePayload,
    BugCreatePlan,
    BugCreateResult,
    BugFormOptions,
    ExistingBug,
    FormOption,
)
from zentao_cli.modules.bugs.enums import (
    AssigneeEvidence,
    BugCreateBuildSource,
    BugCreateError,
    BugCreateOutcome,
    BugPriority,
    BugSeverity,
)
from zentao_cli.modules.bugs.models import BugDetail, BugSummary
from zentao_cli.modules.catalog.models import PersonReference

T = TypeVar("T")

LOCATE_PATTERN: Final = re.compile(r"bug-view-(\d+)", re.IGNORECASE)
_KEYWORDS_SEPARATOR: Final = re.compile(r"[,，;；\s]+")
_BUILD_SEPARATOR: Final = re.compile(r"[,，;；\s]+")


def capped(items: Sequence[T], limit: int) -> tuple[tuple[T, ...], bool]:
    """Bound one server-provided collection and report whether it was cut."""

    if len(items) <= limit:
        return tuple(items), False
    return tuple(items[:limit]), True


def preferred(values: Sequence[FormOption], fallback: str) -> str:
    """Pick the documented default when the server offers it, else its first value."""

    offered = [item.value for item in values]
    if fallback in offered:
        return fallback
    return offered[0] if offered else fallback


def preferred_severity(values: Sequence[FormOption]) -> BugSeverity:
    candidate = _level_value(values, int(DEFAULT_BUG_SEVERITY))
    try:
        return BugSeverity(candidate)
    except ValueError:
        return DEFAULT_BUG_SEVERITY


def preferred_priority(values: Sequence[FormOption]) -> BugPriority:
    candidate = _level_value(values, int(DEFAULT_BUG_PRIORITY))
    try:
        return BugPriority(candidate)
    except ValueError:
        return DEFAULT_BUG_PRIORITY


def _level_value(values: Sequence[FormOption], preferred_level: int) -> int:
    offered = [int(item.value) for item in values if item.value.isdigit()]
    if preferred_level in offered:
        return preferred_level
    return offered[0] if offered else preferred_level


def split_terms(values: Sequence[str], *, limit: int) -> tuple[str, ...]:
    """Split comma/space separated CLI values, keep order and drop duplicates."""

    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        for item in _KEYWORDS_SEPARATOR.split(value):
            term = item.strip()
            if not term or term in seen:
                continue
            seen.add(term)
            result.append(term)
            if len(result) >= limit:
                return tuple(result)
    return tuple(result)


def normalize_draft(draft: BugCreateDraft) -> BugCreateDraft:
    """Normalize user input; titles are single-line, empty optional text is dropped."""

    title = " ".join(draft.title.replace("\r\n", "\n").replace("\r", "\n").split())
    if not title:
        raise CommandError(BugCreateError.INVALID_DRAFT, "Bug 标题不能为空")
    if "\n" in draft.title or len(title) > MAX_CREATE_TITLE_LENGTH:
        raise CommandError(
            BugCreateError.INVALID_DRAFT,
            "Bug 标题不能换行且不能超过 255 字符",
            details={"length": len(title), "max": MAX_CREATE_TITLE_LENGTH},
        )
    steps = draft.steps.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not steps:
        raise CommandError(BugCreateError.INVALID_DRAFT, "Bug 步骤不能为空")
    if len(steps) > MAX_CREATE_STEPS_LENGTH:
        raise CommandError(
            BugCreateError.INVALID_DRAFT,
            "Bug 步骤超出长度上限",
            details={"length": len(steps), "max": MAX_CREATE_STEPS_LENGTH},
        )
    deadline = draft.deadline.strip()
    if deadline:
        try:
            date.fromisoformat(deadline)
        except ValueError as error:
            raise CommandError(
                BugCreateError.INVALID_DRAFT,
                "截止日期必须是 ISO 日期（YYYY-MM-DD）",
                details={"deadline": deadline},
            ) from error
    return BugCreateDraft(
        product_id=draft.product_id,
        project_id=draft.project_id,
        module_id=draft.module_id,
        branch=draft.branch.strip() or DEFAULT_BUG_BRANCH,
        title=title,
        steps=steps,
        type=draft.type.strip(),
        severity=draft.severity,
        priority=draft.priority,
        assigned_to=draft.assigned_to.strip(),
        opened_build=split_terms(draft.opened_build, limit=MAX_CREATE_BUILDS),
        mailto=split_terms(draft.mailto, limit=MAX_CREATE_MAILTO),
        keywords=split_terms(draft.keywords, limit=MAX_CREATE_KEYWORDS),
        deadline=deadline,
    )


def resolve_defaults(draft: BugCreateDraft, options: BugFormOptions) -> BugCreateDraft:
    """Fill omitted type/level fields from the server option lists."""

    return draft.model_copy(
        update={
            "type": draft.type or preferred(options.types, DEFAULT_BUG_TYPE.value),
            "severity": draft.severity or int(preferred_severity(options.severities)),
            "priority": draft.priority or int(preferred_priority(options.priorities)),
        }
    )


def validate_against_options(
    draft: BugCreateDraft,
    options: BugFormOptions,
    assignees: Sequence[PersonReference],
    evidence: AssigneeEvidence,
    *,
    page_builds: Sequence[str] = (),
) -> None:
    """Reject only what the server actually contradicts; absent lists never block."""

    if draft.module_id and options.modules:
        known_modules = {module.id for module in options.modules}
        if draft.module_id not in known_modules:
            raise CommandError(
                BugCreateError.MODULE_NOT_IN_TREE,
                "模块不在当前产品的模块树中",
                details={"module_id": draft.module_id},
            )
    if options.types and draft.type not in {item.value for item in options.types}:
        raise CommandError(
            BugCreateError.TYPE_NOT_AVAILABLE,
            "Bug 类型不在服务端可选项内",
            details={"type": draft.type, "allowed": [item.value for item in options.types]},
        )
    if options.versions and draft.branch not in {item.value for item in options.versions}:
        raise CommandError(
            BugCreateError.VERSION_NOT_AVAILABLE,
            "影响版本不在服务端可选项内",
            details={"branch": draft.branch, "allowed": [item.value for item in options.versions]},
        )
    severities = {item.value for item in options.severities}
    if options.severities and str(draft.severity) not in severities:
        raise CommandError(
            BugCreateError.LEVEL_NOT_AVAILABLE,
            "严重程度不在服务端可选项内",
            details={"severity": draft.severity},
        )
    priorities = {item.value for item in options.priorities}
    if options.priorities and str(draft.priority) not in priorities:
        raise CommandError(
            BugCreateError.LEVEL_NOT_AVAILABLE,
            "优先级不在服务端可选项内",
            details={"priority": draft.priority},
        )
    if draft.opened_build and page_builds:
        unknown = [item for item in draft.opened_build if item not in set(page_builds)]
        if unknown:
            raise CommandError(
                BugCreateError.VERSION_NOT_AVAILABLE,
                "影响版本不在创建页可选构建内",
                details={"builds": unknown, "allowed": list(page_builds)},
            )
    if draft.assigned_to and evidence is AssigneeEvidence.FORM_SELECT:
        accounts = {person.account for person in assignees}
        if draft.assigned_to not in accounts:
            raise CommandError(
                BugCreateError.ASSIGNEE_NOT_AVAILABLE,
                "指派账号不在可指派候选人内",
                details={"assigned_to": draft.assigned_to, "count": len(accounts)},
            )


def render_steps(text: str) -> str:
    """Render plain step text into the HTML the editor would submit."""

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return "".join(f"<p>{escape(line)}</p>" for line in lines)


def build_payload(draft: BugCreateDraft) -> BugCreatePayload:
    return BugCreatePayload(
        product=str(draft.product_id),
        project=str(draft.project_id or 0),
        module=str(draft.module_id),
        branch=draft.branch,
        title=draft.title,
        steps=render_steps(draft.steps),
        type=draft.type,
        severity=str(draft.severity),
        pri=str(draft.priority),
        assignedTo=draft.assigned_to,
        openedBuild=draft.opened_build,
        mailto=draft.mailto,
        keywords=",".join(draft.keywords),
        deadline=draft.deadline,
        status=DEFAULT_BUG_STATUS,
    )


def opened_build_source(
    page_builds: Sequence[str], field_builds: Sequence[str]
) -> BugCreateBuildSource:
    if page_builds:
        return BugCreateBuildSource.FORM_OPTIONS
    if field_builds:
        return BugCreateBuildSource.FIELD_OPTIONS
    return BugCreateBuildSource.UNVALIDATED


def existing_bug(detail: BugDetail) -> ExistingBug:
    opened = detail.lifecycle.opened_by
    return ExistingBug(
        id=detail.id,
        title=detail.title,
        status=detail.status,
        opened_by=opened.account if opened else "",
    )


def existing_summary(summary: BugSummary) -> ExistingBug:
    return ExistingBug(
        id=summary.id,
        title=summary.title,
        status=summary.status,
        opened_by=summary.opened_by or "",
    )


def normalize_title(title: str) -> str:
    """Compare titles the way people read them: whitespace-insensitive."""

    return " ".join(title.split())


def existing_title_matches(
    bugs: Sequence[BugSummary], title: str
) -> tuple[ExistingBug, ...]:
    """Same-title Bugs already on the product list, newest first as scanned."""

    wanted = normalize_title(title)
    return tuple(
        existing_summary(bug)
        for bug in bugs
        if normalize_title(bug.title) == wanted
    )


def duplicate_result(existing: ExistingBug) -> BugCreateResult:
    """Idempotent repeat: report the already existing Bug, never write again."""

    return BugCreateResult(
        outcome=BugCreateOutcome.DUPLICATE_EXISTING,
        bug_id=existing.id,
        matched=("title",),
        existing=True,
        status=existing.status,
    )


def created_bug_id(payload: Mapping[str, Any]) -> int | None:
    """Extract the created Bug id from a success payload; `None` means unknown."""

    for key in ("locate", "url"):
        value = payload.get(key)
        if isinstance(value, str):
            match = LOCATE_PATTERN.search(value)
            if match is not None:
                return int(match.group(1))
    data = payload.get("data")
    identifier = _identifier(data)
    if identifier is not None:
        return identifier
    for key in ("id", "bugID", "bugId"):
        identifier = _identifier(payload.get(key))
        if identifier is not None:
            return identifier
    return None


def _identifier(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.isdigit() and int(value) > 0:
        return int(value)
    if isinstance(value, Mapping):
        for key in ("id", "bugID", "bugId"):
            nested = _identifier(value.get(key))
            if nested is not None:
                return nested
    return None


def classify(bug: ExistingBug, plan: BugCreatePlan, actor: str) -> BugCreateOutcome:
    """Only three answers exist: our new Bug, a pre-existing one, or unknown."""

    if bug.title != plan.payload.title:
        return BugCreateOutcome.UNKNOWN
    if bug.opened_by == actor and bug.id > plan.precondition.before_max_bug_id:
        return BugCreateOutcome.CREATED
    if bug.id <= plan.precondition.before_max_bug_id or bug.opened_by != actor:
        return BugCreateOutcome.DUPLICATE_EXISTING
    return BugCreateOutcome.UNKNOWN


def adoption_candidates(
    bugs: Sequence[ExistingBug], plan: BugCreatePlan, actor: str
) -> tuple[ExistingBug, ...]:
    """A timed-out write may only be adopted when exactly one Bug matches."""

    wanted = normalize_title(plan.payload.title)
    return tuple(
        bug
        for bug in bugs
        if normalize_title(bug.title) == wanted
        and bug.opened_by == actor
        and bug.id > plan.precondition.before_max_bug_id
    )


def compare_payload(
    plan: BugCreatePlan, detail: BugDetail
) -> tuple[tuple[str, ...], tuple[BugCreateFieldMismatch, ...]]:
    """Compare the frozen payload with what the server actually stored."""

    expected = {
        "title": plan.payload.title,
        "product": plan.payload.product,
        "project": plan.payload.project,
        "module": plan.payload.module,
        "type": plan.payload.type,
        "severity": plan.payload.severity,
        "pri": plan.payload.pri,
        "assignedTo": plan.payload.assignedTo,
        "openedBuild": ",".join(sorted(plan.payload.openedBuild)),
    }
    actual = {
        "title": detail.title,
        "product": _reference(detail.context.product),
        "project": _reference(detail.context.project) or "0",
        "module": _reference(detail.context.module) or "0",
        "type": detail.bug_type,
        "severity": "" if detail.severity is None else str(detail.severity),
        "pri": "" if detail.priority is None else str(detail.priority),
        "assignedTo": detail.lifecycle.assigned_to.account if detail.lifecycle.assigned_to else "",
        "openedBuild": ",".join(sorted(str(item.id) for item in detail.context.opened_builds)),
    }
    matched: list[str] = []
    mismatched: list[BugCreateFieldMismatch] = []
    for field, value in expected.items():
        observed = actual[field]
        if observed == value or (observed == "" and value == ""):
            matched.append(field)
        else:
            mismatched.append(
                BugCreateFieldMismatch(field=field, expected=value, actual=observed)
            )
    return tuple(matched), tuple(mismatched)


def _reference(reference: Any) -> str:
    return "" if reference is None or reference.id is None else str(reference.id)


def opened_bug_action_id(detail: BugDetail) -> int | None:
    for action in detail.actions:
        if action.id is not None and action.action.casefold() == "opened":
            return action.id
    return None


def result_from_detail(
    plan: BugCreatePlan, detail: BugDetail, actor: str, *, adopted: bool
) -> BugCreateResult | None:
    """Build the verified result, or `None` when the read-back proves nothing."""

    outcome = classify(existing_bug(detail), plan, actor)
    if outcome is BugCreateOutcome.UNKNOWN:
        return None
    matched, mismatched = compare_payload(plan, detail)
    return BugCreateResult(
        outcome=outcome,
        bug_id=detail.id,
        adopted=adopted,
        matched=matched,
        mismatched=mismatched,
        opened_action_id=opened_bug_action_id(detail),
        status=detail.status,
    )


__all__ = [
    "adoption_candidates",
    "build_payload",
    "capped",
    "classify",
    "compare_payload",
    "created_bug_id",
    "existing_bug",
    "existing_summary",
    "normalize_draft",
    "opened_bug_action_id",
    "opened_build_source",
    "preferred",
    "preferred_priority",
    "preferred_severity",
    "render_steps",
    "resolve_defaults",
    "result_from_detail",
    "split_terms",
    "validate_against_options",
]
