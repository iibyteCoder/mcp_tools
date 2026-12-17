"""Work-module assembly: shared authentication, resource-owned semantics."""

from dataclasses import dataclass

from zentao_cli.adapters import ZentaoGateway
from zentao_cli.modules.efforts import EffortOperation, EffortService, LegacyEffortAdapter
from zentao_cli.modules.tasks import (
    CatalogQueryPort,
    LegacyTaskAdapter,
    TaskService,
    TaskWriteEngine,
)
from zentao_cli.platform import OperationRegistry, OperationStore
from zentao_cli.workflows.daily import DailyService


@dataclass
class WorkServices:
    tasks: TaskService
    task_writes: TaskWriteEngine
    efforts: EffortService
    effort_edits: EffortService
    daily: DailyService

    def register_operations(self, registry: OperationRegistry) -> None:
        # The write engine owns both declared task write actions; TaskService is read-only.
        for operation in self.task_writes.operation:
            registry.register(operation, self.task_writes)
        for service in (self.efforts, self.effort_edits):
            registry.register(service.operation, service)


def create_work_services(
    connection: ZentaoGateway,
    operation_store: OperationStore,
    *,
    catalog: CatalogQueryPort | None = None,
) -> WorkServices:
    tasks = LegacyTaskAdapter(connection)
    efforts = LegacyEffortAdapter(tasks)
    task_service = TaskService(tasks, catalog)
    task_writes = TaskWriteEngine(tasks, operation_store)
    effort_service = EffortService(tasks, efforts, operation_store)
    edit_service = EffortService(tasks, efforts, operation_store, EffortOperation.EDIT_OWN)
    return WorkServices(
        tasks=task_service,
        task_writes=task_writes,
        efforts=effort_service,
        effort_edits=edit_service,
        daily=DailyService(effort_service, task_service),
    )
