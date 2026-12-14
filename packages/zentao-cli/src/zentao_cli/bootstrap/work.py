"""Work-module assembly: shared authentication, resource-owned semantics."""

from dataclasses import dataclass

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.modules.catalog.service import CatalogService
from zentao_cli.modules.efforts.adapters import LegacyEffortAdapter
from zentao_cli.modules.efforts.enums import EffortOperation
from zentao_cli.modules.efforts.service import EffortService
from zentao_cli.modules.tasks.adapters import LegacyTaskAdapter
from zentao_cli.modules.tasks.service import TaskService
from zentao_cli.platform.operations.registry import OperationRegistry
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.workflows.daily import DailyService


@dataclass
class WorkServices:
    tasks: TaskService
    efforts: EffortService
    effort_edits: EffortService
    daily: DailyService

    def register_operations(self, registry: OperationRegistry) -> None:
        for service in (self.tasks, self.efforts, self.effort_edits):
            registry.register(service.operation, service)


def create_work_services(
    connection: ZentaoGateway,
    operation_store: OperationStore,
    *,
    catalog: CatalogService | None = None,
) -> WorkServices:
    tasks = LegacyTaskAdapter(connection)
    efforts = LegacyEffortAdapter(tasks)
    task_service = TaskService(tasks, operation_store, catalog)
    effort_service = EffortService(tasks, efforts, operation_store)
    edit_service = EffortService(tasks, efforts, operation_store, EffortOperation.EDIT_OWN)
    return WorkServices(
        task_service, effort_service, edit_service, DailyService(effort_service, task_service)
    )
