"""OSS task-estimate implementation inventory."""

from zentao_cli.domain.access import BackendName
from zentao_cli.domain.capabilities import OperationCapability

from .enums import EffortOperation

CAPABILITIES = (
    OperationCapability(operation=EffortOperation.LIST, backends=(BackendName.LEGACY,)),
    OperationCapability(
        operation=EffortOperation.ADD,
        backends=(BackendName.LEGACY,),
        limits={"single_person_root_task_only": True, "remaining_required": True},
    ),
    OperationCapability(
        operation=EffortOperation.EDIT_OWN,
        backends=(BackendName.LEGACY,),
        limits={"own_record_only": True, "single_person_root_task_only": True},
    ),
)
