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
MAX_FORM_OPTIONS: Final = 500
MAX_ASSIGNABLE_PEOPLE: Final = 100
