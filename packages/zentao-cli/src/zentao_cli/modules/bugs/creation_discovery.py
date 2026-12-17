"""Read-only Bug creation discovery: server form options, defaults and assignees.

The server form endpoint is the only source of truth for modules, types,
versions, severities, priorities and assignable accounts; the local enums only
name known values and preferred defaults, they never reject a server value.
Writing a Bug is a separate module (``creation.py``).
"""

from __future__ import annotations

from zentao_cli.domain import ApiError, BackendName, CommandError
from zentao_cli.modules.bugs.constants import (
    DEFAULT_BUG_TYPE,
    DEFAULT_BUG_VERSION,
    MAX_ASSIGNABLE_PEOPLE,
)
from zentao_cli.modules.bugs.creation_models import (
    BugCreationOptions,
    BugFormDefaults,
)
from zentao_cli.modules.bugs.creation_policy import (
    capped,
    preferred,
    preferred_priority,
    preferred_severity,
)
from zentao_cli.modules.bugs.enums import AssigneeEvidence, BugFormError, BugOperation
from zentao_cli.modules.bugs.ports import BugFormPort
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import OperationError

_ASSIGNEES_FIELD = "assignees"


async def assignables_with_evidence(
    port: BugFormPort, product_id: int, project_id: int | None
) -> tuple[tuple[PersonReference, ...], AssigneeEvidence]:
    """An unparseable or failing people list degrades instead of aborting."""

    try:
        people = await port.assignables(product_id, project_id)
    except ApiError:
        # Session expiry is an AuthenticationError, so it still surfaces.
        return (), AssigneeEvidence.UNAVAILABLE
    if not people:
        return (), AssigneeEvidence.UNAVAILABLE
    return people, AssigneeEvidence.FORM_SELECT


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

    async def options(self, product_id: int, project_id: int | None = None) -> BugCreationOptions:
        self._supported()
        if product_id < 1 or (project_id is not None and project_id < 1):
            raise CommandError(
                BugFormError.INVALID_SCOPE,
                "产品与项目 ID 必须是正整数",
                details={"product_id": product_id, "project_id": project_id},
            )
        form = await self._port.form_options(product_id, project_id)
        assignees, evidence = await assignables_with_evidence(self._port, product_id, project_id)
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


__all__ = ["BugCreationService", "assignables_with_evidence"]
