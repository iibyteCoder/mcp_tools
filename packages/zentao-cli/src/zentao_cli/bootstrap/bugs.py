"""Bug module assembly: one read service plus single write-operation instances."""

from __future__ import annotations

from dataclasses import dataclass

from zentao_cli.modules.bugs import (
    BugAssignmentService,
    BugCreateService,
    BugCreationService,
    BugGateway,
    BugOperations,
    BugQueryService,
    BugResolutionService,
    CommentWorkflow,
    register_bug_operations,
)
from zentao_cli.platform import OperationRegistry, OperationStore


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
