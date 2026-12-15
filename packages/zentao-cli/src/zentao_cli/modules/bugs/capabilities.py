"""Offline declaration of implemented Bug operations, not an authorization claim."""

from zentao_cli.domain.access import BackendName
from zentao_cli.domain.capabilities import OperationCapability
from zentao_cli.modules.bugs.constants import (
    BUG_CREATE_FORM_FIELDS,
    EVIDENCE_EXTENSION,
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
)
from zentao_cli.modules.bugs.enums import BugOperation, BugVendorField

CAPABILITIES = (
    *(
        OperationCapability(operation=operation, backends=(BackendName.LEGACY, BackendName.REST_V1))
        for operation in (BugOperation.LIST, BugOperation.SHOW, BugOperation.EXPORT)
    ),
    OperationCapability(
        operation=BugOperation.OPTIONS,
        backends=(BackendName.LEGACY,),
        # Keyed to the real `qa bug options` payload: the command also returns
        # severities, priorities and assignees, not just the module/type/build tree.
        limits={
            "server_authoritative": True,
            "includes": [
                "modules",
                "types",
                "versions",
                "severities",
                "priorities",
                "assignees",
            ],
        },
    ),
    OperationCapability(
        operation=BugOperation.CREATE,
        backends=(BackendName.LEGACY,),
        limits={
            "single_target": True,
            "server_authoritative": True,
            "fields": list(BUG_CREATE_FORM_FIELDS),
            "attachments": [EVIDENCE_EXTENSION],
            "max_files": MAX_EVIDENCE_FILES,
            "max_bytes": MAX_EVIDENCE_BYTES,
        },
    ),
    OperationCapability(
        operation=BugOperation.ASSIGN,
        backends=(BackendName.LEGACY,),
        limits={"single_target": True, "account_field": BugVendorField.ASSIGNED_TO.value},
    ),
    OperationCapability(
        operation=BugOperation.RESOLVE,
        backends=(BackendName.LEGACY,),
        limits={"single_target": True},
    ),
    OperationCapability(
        operation=BugOperation.COMMENT,
        backends=(BackendName.LEGACY,),
        limits={
            "attachments": [EVIDENCE_EXTENSION],
            "max_files": MAX_EVIDENCE_FILES,
            "max_bytes": MAX_EVIDENCE_BYTES,
        },
    ),
    OperationCapability(
        operation=BugOperation.COMMENT_EDIT,
        backends=(BackendName.LEGACY,),
        limits={
            "own_comment_only": True,
            "attachments": [EVIDENCE_EXTENSION],
            "max_files": MAX_EVIDENCE_FILES,
        },
    ),
)
