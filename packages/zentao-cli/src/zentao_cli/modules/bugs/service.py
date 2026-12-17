"""Bug reads, exports, and views; write operations live in their own modules."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Sequence
from pathlib import Path

from pydantic import Field, model_validator

from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.evidence import export_bug, export_bugs
from zentao_cli.modules.bugs.evidence_models import BatchFailure, ExportResult
from zentao_cli.modules.bugs.models import BugQuery, BugSummary
from zentao_cli.modules.bugs.ports import BugReadPort
from zentao_cli.modules.bugs.views import project_bug_view


class BugListResult(DomainModel):
    """Stable `qa bug list` payload; `returned` always mirrors the item count."""

    bugs: tuple[BugSummary, ...]
    returned: int = Field(ge=0)

    @model_validator(mode="after")
    def validate_returned(self) -> BugListResult:
        if self.returned != len(self.bugs):
            raise ValueError("returned 必须等于 bugs 的条数")
        return self


class BugExportResult(DomainModel):
    """Stable `qa bug export` payload; `details` exists only when requested."""

    root: str
    requested: int = Field(ge=0)
    succeeded: int = Field(ge=0)
    failed: tuple[BatchFailure, ...] = ()
    details: tuple[ExportResult, ...] | None = None


class BugQueryService:
    """Small stable read interface over Bug queries, exports and views."""

    def __init__(self, gateway: BugReadPort) -> None:
        self._gateway = gateway

    def iter(self, query: BugQuery) -> AsyncIterator[BugSummary]:
        return self._gateway.iter_bugs(query)

    # `list` is shadowed by this very method inside the class body, and
    # `from __future__ import annotations` makes the annotation a lazily
    # resolved string, so the class-scope name lookup would find the method
    # instead of the builtin.
    async def list(self, query: BugQuery) -> BugListResult:
        items = await self._gateway.bugs(query)
        return BugListResult(bugs=items, returned=len(items))

    async def views(
        self, bug_ids: Sequence[int], view: str
    ) -> JsonObject | builtins.list[JsonObject]:
        # `raw` and `full` stay JSON-shaped: one boundary type, no vendor model.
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
    ) -> BugExportResult:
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
        return BugExportResult(
            root=str(output.expanduser().resolve()),
            requested=len(bug_ids),
            succeeded=len(succeeded),
            failed=failed,
            details=succeeded if details else None,
        )


__all__ = ["BugExportResult", "BugListResult", "BugQueryService"]
