from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from zentao_cli.modules.bugs.assignment import BugAssignmentService
from zentao_cli.modules.bugs.comments import CommentWorkflow
from zentao_cli.modules.bugs.evidence import export_bug, export_bugs
from zentao_cli.modules.bugs.evidence_models import BatchFailure, ExportResult
from zentao_cli.modules.bugs.models import BugQuery, BugSummary
from zentao_cli.modules.bugs.mutation_models import CommentPlan
from zentao_cli.modules.bugs.ports import BugPort
from zentao_cli.modules.bugs.resolution import ResolutionWorkflow
from zentao_cli.modules.bugs.resolution_models import ResolveIntent
from zentao_cli.modules.bugs.views import project_bug_view
from zentao_cli.platform.operations.store import OperationStore


class BugService:
    """Small stable interface over cohesive internal use-case modules."""

    def __init__(self, gateway: BugPort, operation_store: OperationStore | None = None) -> None:
        self._gateway = gateway
        self._operation_store = operation_store
        self.resolution = ResolutionWorkflow(gateway, operation_store)
        self._assignment = (
            BugAssignmentService(gateway, operation_store)
            if operation_store is not None
            else None
        )

    @property
    def assignment(self) -> BugAssignmentService:
        if self._assignment is None:
            raise RuntimeError("OperationStore must be configured for assignment plans")
        return self._assignment

    @property
    def comments(self) -> CommentWorkflow:
        if self._operation_store is None:
            raise RuntimeError("OperationStore must be configured for comment operations")
        return CommentWorkflow(self._gateway, self._operation_store)

    async def comment_inspect(self, bug_id: int) -> dict[str, Any]:
        return await self.comments.inspect(bug_id)

    async def comment_plan(
        self, bug_id: int, body: str, attachments: tuple[Path, ...], edit_action: int | None = None
    ) -> dict[str, Any]:
        return (
            await self.comments.plan(bug_id, body, attachments, edit_action=edit_action)
        ).model_dump(mode="json")

    async def comment_apply(self, plan: CommentPlan, confirm: int) -> dict[str, Any]:
        return await self.comments.apply(plan, confirm=confirm)

    @property
    def gateway(self) -> BugPort:
        return self._gateway

    def iter(self, query: BugQuery) -> AsyncIterator[BugSummary]:
        return self._gateway.iter_bugs(query)

    async def list(self, query: BugQuery) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in await self._gateway.bugs(query)]

    async def views(self, bug_ids: Sequence[int], view: str) -> Any:
        values = [
            project_bug_view(detail, view) for detail in await self._gateway.bug_details(bug_ids)
        ]
        return values[0] if len(values) == 1 else values

    async def export(
        self,
        bug_ids: Sequence[int],
        output: Path,
        *,
        attachments: bool,
        overwrite: bool,
        details: bool,
    ) -> dict[str, Any]:
        if len(bug_ids) == 1:
            single = await export_bug(
                self._gateway,
                bug_ids[0],
                output,
                download_attachments=attachments,
                overwrite=overwrite,
            )
            succeeded: tuple[ExportResult, ...] = (single,)
            failed: tuple[BatchFailure, ...] = ()
        else:
            batch = await export_bugs(
                self._gateway,
                tuple(bug_ids),
                output,
                download_attachments=attachments,
                overwrite=overwrite,
            )
            succeeded, failed = batch.succeeded, batch.failed
        result: dict[str, Any] = {
            "root": str(output.expanduser().resolve()),
            "requested": len(bug_ids),
            "succeeded": len(succeeded),
            "failed": [item.model_dump(mode="json") for item in failed],
        }
        if details:
            result["details"] = [item.model_dump(mode="json") for item in succeeded]
        return result

    async def resolve(self, intent: ResolveIntent) -> dict[str, Any]:
        return await self.resolution.execute(intent)

    async def plan_resolution(self, intent: ResolveIntent) -> dict[str, Any]:
        from zentao_cli.modules.bugs.operations import ResolveHandler

        if self._operation_store is None:
            raise RuntimeError("OperationStore must be configured for resolution plans")
        return await ResolveHandler(self.gateway, self._operation_store).plan(intent)

    async def plan_assignment(self, bug_id: int, assigned_to: str) -> dict[str, Any]:
        return await self.assignment.plan(bug_id, assigned_to)
