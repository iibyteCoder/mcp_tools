"""Offline implementation inventory; permissions require object inspection."""

from zentao_cli.domain.access import BackendName
from zentao_cli.domain.capabilities import OperationCapability

from .enums import TaskOperation

CAPABILITIES = (
    *(
        OperationCapability(operation=operation, backends=(BackendName.LEGACY,))
        for operation in (TaskOperation.LIST, TaskOperation.SHOW, TaskOperation.INSPECT)
    ),
    OperationCapability(
        operation=TaskOperation.EDIT,
        backends=(BackendName.LEGACY,),
        limits={"single_person_root_task_only": True, "open_task_only": True},
    ),
    OperationCapability(
        operation=TaskOperation.FINISH,
        backends=(BackendName.LEGACY,),
        limits={
            "single_person_root_task_only": True,
            "open_task_only": True,
            "comment_required": True,
            "terminal_state": True,
        },
    ),
)
