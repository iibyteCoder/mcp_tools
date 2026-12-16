"""Server-authoritative Bug creation form options, drafts, plans and results."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.bugs.constants import (
    BUG_PRIORITY_MAX,
    BUG_PRIORITY_MIN,
    BUG_SEVERITY_MAX,
    BUG_SEVERITY_MIN,
    MAX_EVIDENCE_FILES,
)
from zentao_cli.modules.bugs.enums import (
    AssigneeEvidence,
    BugCreateBuildSource,
    BugCreateOutcome,
    BugOperation,
    BugPriority,
    BugSeverity,
)
from zentao_cli.modules.bugs.mutation_models import EvidenceFile
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.workflow import OperationPlan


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


class BugCreateDraft(DomainModel):
    """User input before normalization; levels are the only closed range (1-4)."""

    product_id: int = Field(gt=0)
    project_id: int | None = Field(default=None, gt=0)
    module_id: int = Field(default=0, ge=0)
    branch: str = ""
    title: str = Field(min_length=1)
    steps: str = Field(min_length=1)
    type: str = ""
    severity: int | None = Field(default=None, ge=BUG_SEVERITY_MIN, le=BUG_SEVERITY_MAX)
    priority: int | None = Field(default=None, ge=BUG_PRIORITY_MIN, le=BUG_PRIORITY_MAX)
    assigned_to: str = ""
    opened_build: tuple[str, ...] = ()
    mailto: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    deadline: str = ""


class BugCreatePayload(DomainModel):
    """The exact whitelisted wire form, frozen into the plan and posted verbatim."""

    product: str = Field(min_length=1)
    project: str = "0"
    module: str = "0"
    branch: str
    title: str = Field(min_length=1)
    steps: str = Field(min_length=1)
    type: str = Field(min_length=1)
    severity: str = Field(min_length=1)
    pri: str = Field(min_length=1)
    assignedTo: str = ""
    openedBuild: tuple[str, ...] = ()
    mailto: tuple[str, ...] = ()
    keywords: str = ""
    deadline: str = ""
    status: str = "active"


class ExistingBug(DomainModel):
    """One already existing Bug, as far as the create scan can see it."""

    id: int = Field(gt=0)
    title: str = ""
    status: str = ""
    opened_by: str = ""


class BugCreatePrecondition(DomainModel):
    """Frozen target state: the adopted-id boundary and same-title candidates."""

    product_id: int = Field(gt=0)
    project_id: int | None = None
    module_id: int = Field(default=0, ge=0)
    before_max_bug_id: int = Field(default=0, ge=0)
    existing_bugs: tuple[ExistingBug, ...] = ()
    assignee_evidence: AssigneeEvidence = AssigneeEvidence.UNAVAILABLE
    # Frozen at plan time so a later apply can never upload different bytes.
    evidence: tuple[EvidenceFile, ...] = Field(default=(), max_length=MAX_EVIDENCE_FILES)
    # The creation page form and the field-options endpoint disagree on build
    # lists, so the accepted `openedBuild` values are validated against the
    # creation page and this records which source was actually used.
    opened_build_source: BugCreateBuildSource = BugCreateBuildSource.UNVALIDATED


class BugCreatePlan(OperationPlan):
    """Frozen create plan: exact payload plus the state it was validated against."""

    schema_version: Literal["zentao-cli.bug-create-plan/v1"] = "zentao-cli.bug-create-plan/v1"
    operation: Literal[BugOperation.CREATE] = BugOperation.CREATE
    payload: BugCreatePayload
    precondition: BugCreatePrecondition


class BugCreateFieldMismatch(DomainModel):
    """One field whose read-back value differs from the frozen payload."""

    field: str
    expected: str
    actual: str


class BugCreateResult(DomainModel):
    """Verified create outcome; only `created` and `duplicate_existing` are results."""

    outcome: BugCreateOutcome
    bug_id: int | None = None
    adopted: bool = False
    existing: bool = False
    matched: tuple[str, ...] = ()
    mismatched: tuple[BugCreateFieldMismatch, ...] = ()
    opened_action_id: int | None = None
    status: str = ""


__all__ = [
    "BugCreateDraft",
    "BugCreateFieldMismatch",
    "BugCreatePayload",
    "BugCreatePlan",
    "BugCreatePrecondition",
    "BugCreateResult",
    "BugCreationOptions",
    "BugFormDefaults",
    "BugFormOptions",
    "BugModuleOption",
    "ExistingBug",
    "FormOption",
]
