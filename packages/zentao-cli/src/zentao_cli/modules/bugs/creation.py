"""Read-only discovery and defaults for the Bug creation form.

The server form endpoint is the only source of truth for modules, types,
versions, severities, priorities and assignable accounts; the local enums only
name known values and preferred defaults, they never reject a server value.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, TypeVar

from zentao_cli.domain import ApiError, BackendName, CommandError
from zentao_cli.modules.bugs.constants import (
    DEFAULT_BUG_PRIORITY,
    DEFAULT_BUG_SEVERITY,
    DEFAULT_BUG_TYPE,
    DEFAULT_BUG_VERSION,
    MAX_ASSIGNABLE_PEOPLE,
)
from zentao_cli.modules.bugs.creation_models import (
    BugCreationOptions,
    BugFormDefaults,
    FormOption,
)
from zentao_cli.modules.bugs.enums import (
    AssigneeEvidence,
    BugFormError,
    BugOperation,
    BugPriority,
    BugSeverity,
)
from zentao_cli.modules.bugs.ports import BugFormPort
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import OperationError

T = TypeVar("T")

_ASSIGNEES_FIELD: Final = "assignees"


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


class BugCreationService:
    """Owns read-only Bug creation discovery; writing a Bug is a separate module."""

    def __init__(self, port: BugFormPort) -> None:
        self._port = port

    def _supported(self) -> None:
        if self._port.backend_name != BackendName.LEGACY:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前后端不支持 Bug 创建表单选项发现",
                details={
                    "backend": self._port.backend_name,
                    "capability": BugOperation.OPTIONS,
                },
            )

    async def options(
        self, product_id: int, project_id: int | None = None
    ) -> BugCreationOptions:
        self._supported()
        if product_id < 1 or (project_id is not None and project_id < 1):
            raise CommandError(
                BugFormError.INVALID_SCOPE,
                "产品与项目 ID 必须是正整数",
                details={"product_id": product_id, "project_id": project_id},
            )
        form = await self._port.form_options(product_id, project_id)
        assignees, evidence = await self._assignables(product_id, project_id)
        people, people_cut = capped(assignees, MAX_ASSIGNABLE_PEOPLE)
        truncated = (*form.truncated, _ASSIGNEES_FIELD) if people_cut else form.truncated
        return BugCreationOptions(
            product_id=product_id,
            project_id=project_id,
            modules=form.modules,
            types=form.types,
            versions=form.versions,
            severities=form.severities,
            priorities=form.priorities,
            truncated=truncated,
            assignees=people,
            assignee_evidence=evidence,
            defaults=BugFormDefaults(
                type=preferred(form.types, DEFAULT_BUG_TYPE.value),
                version=preferred(form.versions, DEFAULT_BUG_VERSION),
                severity=preferred_severity(form.severities),
                priority=preferred_priority(form.priorities),
            ),
        )

    async def _assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[tuple[PersonReference, ...], AssigneeEvidence]:
        """An unparseable or failing people list degrades instead of aborting."""

        try:
            people = await self._port.assignables(product_id, project_id)
        except ApiError:
            # Session expiry is an AuthenticationError, so it still surfaces.
            return (), AssigneeEvidence.UNAVAILABLE
        if not people:
            return (), AssigneeEvidence.UNAVAILABLE
        return people, AssigneeEvidence.FORM_SELECT


__all__ = [
    "BugCreationService",
    "capped",
    "preferred",
    "preferred_priority",
    "preferred_severity",
]
