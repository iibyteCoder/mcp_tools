"""Work-module assembly: shared authentication, resource-owned semantics."""

from dataclasses import dataclass

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.modules.efforts.adapters import LegacyEffortAdapter
from zentao_cli.modules.efforts.enums import EffortOperation
from zentao_cli.modules.efforts.service import EffortService
from zentao_cli.modules.tasks.adapters import LegacyTaskAdapter
from zentao_cli.modules.tasks.ports import CatalogQueryPort
from zentao_cli.modules.tasks.service import TaskService
from zentao_cli.modules.tasks.write_engine import TaskWriteEngine
from zentao_cli.platform.operations.registry import OperationRegistry
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.workflows.daily import DailyService


@dataclass
class WorkServices:
    tasks: TaskService
    task_writes: TaskWriteEngine
    efforts: EffortService
    effort_edits: EffortService
    daily: DailyService

    def register_operations(self, registry: OperationRegistry) -> None:
        # The write engine owns both declared actions; the v1 service stays as the
        # compatibility handler for journals frozen with the task-plan/v1 schema.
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
    task_service = TaskService(tasks, operation_store, catalog)
    task_writes = TaskWriteEngine(tasks, operation_store, legacy=task_service)
    effort_service = EffortService(tasks, efforts, operation_store)
    edit_service = EffortService(tasks, efforts, operation_store, EffortOperation.EDIT_OWN)
    return WorkServices(
        tasks=task_service,
        task_writes=task_writes,
        efforts=effort_service,
        effort_edits=edit_service,
        daily=DailyService(effort_service, task_service),
    )
