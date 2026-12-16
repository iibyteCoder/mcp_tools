"""Evidence limits, routes and defaults shared by validation, adapters and discovery."""

from typing import Final

from zentao_cli.modules.bugs.enums import BugPriority, BugSeverity, BugType

MAX_EVIDENCE_FILES: Final = 10
MAX_EVIDENCE_BYTES: Final = 10 * 1024 * 1024
EVIDENCE_EXTENSION: Final = "png"
PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
EXPORT_ATTACHMENT_ATTEMPTS: Final = 2

# Read-only Bug creation form discovery; the server form stays the only source.
BUG_FORM_OPTIONS_ROUTE: Final = "bug-ajaxGetBugFieldOptions-{product_id}-{project_id}.json"
BUG_ASSIGNEES_BY_PROJECT_ROUTE: Final = "bug-ajaxLoadAssignedTo-{project_id}.json"
BUG_ASSIGNEES_BY_PRODUCT_ROUTE: Final = "bug-ajaxLoadProjectTeamMembers-{product_id}.json"
DEFAULT_BUG_TYPE: Final = BugType.CODE_ERROR
DEFAULT_BUG_VERSION: Final = "trunk"
DEFAULT_BUG_SEVERITY: Final = BugSeverity.LEVEL_3
DEFAULT_BUG_PRIORITY: Final = BugPriority.LEVEL_3
# The levels are a closed 1..N range; derive both ends from the enums so a new
# level cannot silently disagree with the validation bounds.
BUG_SEVERITY_MIN: Final = int(min(BugSeverity))
BUG_SEVERITY_MAX: Final = int(max(BugSeverity))
BUG_PRIORITY_MIN: Final = int(min(BugPriority))
BUG_PRIORITY_MAX: Final = int(max(BugPriority))
MAX_FORM_OPTIONS: Final = 500
MAX_ASSIGNABLE_PEOPLE: Final = 100

# Bug creation: the live form endpoint is `bug-create-{product}-{branch}.html`
# and its form posts back to itself; context segments are appended explicitly.
BUG_CREATE_ROUTE: Final = "bug-create-{product_id}-{branch}-{module_id}-{project_id}.html"
DEFAULT_BUG_BRANCH: Final = "trunk"
DEFAULT_BUG_STATUS: Final = "active"
MAX_CREATE_SCAN: Final = 50
MAX_CREATE_TITLE_LENGTH: Final = 255
MAX_CREATE_STEPS_LENGTH: Final = 20_000
MAX_CREATE_BUILDS: Final = 5
MAX_CREATE_MAILTO: Final = 5
MAX_CREATE_KEYWORDS: Final = 10
BUG_CREATE_FORM_FIELDS: Final = (
    "product",
    "project",
    "module",
    "title",
    "steps",
    "type",
    "severity",
    "pri",
    "assignedTo",
    "keywords",
    "deadline",
    "status",
    "uid",
)
BUG_CREATE_MULTI_FIELDS: Final = (
    ("openedBuild", "openedBuild[]"),
    ("mailto", "mailto[]"),
    ("images", "files[]"),
)
