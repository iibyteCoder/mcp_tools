"""Bug module assembly: one read service plus single write-operation instances."""

from __future__ import annotations

from dataclasses import dataclass

from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.bugs.assignment import BugAssignmentService
from zentao_cli.modules.bugs.comments import CommentWorkflow
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_discovery import BugCreationService
from zentao_cli.modules.bugs.operations import BugOperations, register_bug_operations
from zentao_cli.modules.bugs.resolution import BugResolutionService
from zentao_cli.modules.bugs.service import BugQueryService
from zentao_cli.platform.operations.registry import OperationRegistry
from zentao_cli.platform.operations.store import OperationStore


@dataclass(frozen=True)
class BugServices:
    query: BugQueryService
    operations: BugOperations
    creation: BugCreationService

    def register_operations(self, registry: OperationRegistry) -> None:
        register_bug_operations(self.operations, registry)


def create_bug_services(gateway: BugGateway, store: OperationStore) -> BugServices:
    return BugServices(
        query=BugQueryService(gateway),
        operations=BugOperations(
            assignment=BugAssignmentService(gateway, store),
            resolution=BugResolutionService(gateway, store),
            comment=CommentWorkflow(gateway, store),
            creation=BugCreateService(gateway, store),
        ),
        creation=BugCreationService(gateway),
    )


__all__ = ["BugServices", "create_bug_services"]
