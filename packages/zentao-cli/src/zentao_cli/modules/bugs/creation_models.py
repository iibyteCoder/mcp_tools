"""Server-authoritative Bug creation form options."""

from __future__ import annotations

from pydantic import Field

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.bugs.enums import AssigneeEvidence, BugPriority, BugSeverity
from zentao_cli.modules.catalog.models import PersonReference


class FormOption(DomainModel):
    """One value the server offers; the local side never closes the value set."""

    value: str = Field(min_length=1)
    label: str


class BugModuleOption(DomainModel):
    """One Bug module the server form offers."""

    id: int = Field(ge=0)
    name: str


class BugFormDefaults(DomainModel):
    """Defaults chosen from the server option lists, never invented locally."""

    type: str
    version: str
    severity: BugSeverity
    priority: BugPriority


class BugFormOptions(DomainModel):
    """Option sets the server form offers for one product/project scope."""

    modules: tuple[BugModuleOption, ...]
    types: tuple[FormOption, ...]
    versions: tuple[FormOption, ...]
    severities: tuple[FormOption, ...]
    priorities: tuple[FormOption, ...]
    truncated: tuple[str, ...] = ()


class BugCreationOptions(BugFormOptions):
    """Complete read-only answer of `qa bug options`."""

    product_id: int = Field(gt=0)
    project_id: int | None = Field(default=None, gt=0)
    assignees: tuple[PersonReference, ...] = ()
    assignee_evidence: AssigneeEvidence
    defaults: BugFormDefaults


__all__ = [
    "BugCreationOptions",
    "BugFormDefaults",
    "BugFormOptions",
    "BugModuleOption",
    "FormOption",
]
