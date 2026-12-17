"""Typed application service container; resources own their use cases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from zentao_cli.application.ports import ConnectionPort
from zentao_cli.application.services import FileService, RawService
from zentao_cli.domain import AuthenticationState, BackendCapabilities, IdentitySummary, ProbeResult
from zentao_cli.modules.bugs.creation_discovery import BugCreationService
from zentao_cli.modules.bugs.operations import BugOperations
from zentao_cli.modules.bugs.service import BugQueryService
from zentao_cli.modules.catalog.service import CatalogService
from zentao_cli.modules.efforts.service import EffortService
from zentao_cli.modules.tasks.service import TaskService
from zentao_cli.modules.tasks.write_engine import TaskWriteEngine
from zentao_cli.workflows.daily import DailyService

if TYPE_CHECKING:
    from zentao_cli.platform.operations import OperationService


@dataclass
class ZentaoApplication:
    connection: ConnectionPort
    bugs: BugQueryService
    bug_ops: BugOperations
    bug_creation: BugCreationService
    catalog: CatalogService
    files: FileService
    raw: RawService
    ops: OperationService
    tasks: TaskService
    task_writes: TaskWriteEngine
    efforts: EffortService
    effort_edits: EffortService
    daily: DailyService

    @property
    def backend_name(self) -> str:
        return self.connection.backend_name

    @property
    def capabilities(self) -> BackendCapabilities:
        return self.connection.capabilities

    @property
    def authentication(self) -> AuthenticationState:
        return self.connection.authentication

    async def identity(self) -> IdentitySummary:
        return await self.connection.me()

    async def server_info(self) -> ProbeResult:
        return await self.connection.server_info()
