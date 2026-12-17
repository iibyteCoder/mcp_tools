"""Daily workflow implementation inventory."""

from zentao_cli.domain import BackendName, OperationCapability

from .models import DailyOperation

CAPABILITIES = (
    OperationCapability(
        operation=DailyOperation.SHOW,
        backends=(BackendName.LEGACY,),
        limits={"visible_scope_only": True, "partial_results_explicit": True},
    ),
    OperationCapability(operation=DailyOperation.EXPORT, backends=(BackendName.LEGACY,)),
)
