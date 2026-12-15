"""Single-instance Bug operations registered for generic journal dispatch."""

from __future__ import annotations

from dataclasses import dataclass

from zentao_cli.modules.bugs.assignment import BugAssignmentService
from zentao_cli.modules.bugs.comments import CommentWorkflow
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.enums import BugOperation
from zentao_cli.modules.bugs.resolution import BugResolutionService
from zentao_cli.platform.operations import OperationRegistry


@dataclass(frozen=True)
class BugOperations:
    """The only constructed instances of each Bug write operation."""

    assignment: BugAssignmentService
    resolution: BugResolutionService
    comment: CommentWorkflow
    creation: BugCreateService

    def register(self, registry: OperationRegistry) -> None:
        register_bug_operations(self, registry)


def register_bug_operations(operations: BugOperations, registry: OperationRegistry) -> None:
    registry.register(BugOperation.ASSIGN, operations.assignment)
    registry.register(BugOperation.RESOLVE, operations.resolution)
    registry.register(BugOperation.COMMENT, operations.comment)
    registry.register(BugOperation.COMMENT_EDIT, operations.comment)
    registry.register(BugOperation.CREATE, operations.creation)


__all__ = ["BugOperations", "register_bug_operations"]
