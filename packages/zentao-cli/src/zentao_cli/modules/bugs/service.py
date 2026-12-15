"""Bug reads, exports, and views; write operations live in their own modules."""

from __future__ import annotations

import builtins
from collections.abc import AsyncIterator, Sequence
from pathlib import Path
from typing import Any

from zentao_cli.modules.bugs.evidence import export_bug, export_bugs
from zentao_cli.modules.bugs.evidence_models import BatchFailure, ExportResult
from zentao_cli.modules.bugs.models import BugQuery, BugSummary
from zentao_cli.modules.bugs.ports import BugReadPort
from zentao_cli.modules.bugs.views import project_bug_view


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
    async def list(self, query: BugQuery) -> builtins.list[dict[str, Any]]:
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


__all__ = ["BugQueryService"]
