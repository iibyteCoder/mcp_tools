"""The only production composition entry point."""

from __future__ import annotations

from pathlib import Path
from time import perf_counter
from types import TracebackType

import httpx
from platformdirs import user_data_dir

from zentao_cli.adapters.authentication import SessionVault, build_session_vault
from zentao_cli.adapters.config import ResolvedCredential, resolve_credential
from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.probe import probe
from zentao_cli.application.diagnostics import (
    AuthenticationCheck,
    ConfigurationCheck,
    CredentialCheck,
    DiagnosticReport,
    DiagnosticTimings,
)
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.application.services import FileService, RawService
from zentao_cli.bootstrap.bugs import create_bug_services
from zentao_cli.bootstrap.work import create_work_services
from zentao_cli.domain import AuthenticationError, Profile
from zentao_cli.domain.access import IdentitySummary
from zentao_cli.domain.capabilities import UNKNOWN_CAPABILITIES
from zentao_cli.domain.limits import DEFAULT_CONCURRENCY
from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.catalog.adapters import CatalogGateway
from zentao_cli.modules.catalog.service import CatalogService
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations import OperationRegistry, OperationService
from zentao_cli.platform.operations.store import OperationStore


class ApplicationRuntime:
    def __init__(
        self,
        profile: Profile,
        *,
        concurrency: int = DEFAULT_CONCURRENCY,
        transport: httpx.AsyncBaseTransport | None = None,
        credential: ResolvedCredential | None = None,
        session_vault: SessionVault | None = None,
    ) -> None:
        resolved = credential or resolve_credential(profile, required=False)
        self._client = ZentaoGateway(
            profile,
            resolved.secret,
            concurrency=concurrency,
            transport=transport,
            session_vault=session_vault or build_session_vault(),
        )
        scope = content_digest(
            {
                "server": profile.base_url,
                "account": profile.account,
                "backend": profile.backend.value,
            }
        )
        store = OperationStore(Path(user_data_dir("zentao-cli")) / "operations", scope)
        bugs = create_bug_services(BugGateway(self._client), store)
        registry = OperationRegistry()
        bugs.register_operations(registry)
        catalog = CatalogService(CatalogGateway(self._client))
        work = create_work_services(self._client, store, catalog=catalog)
        work.register_operations(registry)
        self.application = ZentaoApplication(
            connection=self._client,
            bugs=bugs.query,
            bug_ops=bugs.operations,
            bug_creation=bugs.creation,
            catalog=catalog,
            files=FileService(self._client),
            raw=RawService(self._client),
            ops=OperationService(store, registry),
            tasks=work.tasks,
            task_writes=work.task_writes,
            efforts=work.efforts,
            effort_edits=work.effort_edits,
            daily=work.daily,
        )

    async def __aenter__(self) -> ZentaoApplication:
        await self._client.connect()
        return self.application

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        del exc_type, exc, traceback
        await self._client.close()


def _elapsed_ms(started: float) -> int:
    return max(0, round((perf_counter() - started) * 1000))


async def diagnose(
    profile: Profile,
    *,
    concurrency: int = DEFAULT_CONCURRENCY,
    credential: ResolvedCredential | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    session_vault: SessionVault | None = None,
) -> DiagnosticReport:
    """Produce one complete diagnostic report without duplicate authentication probes."""

    total_started = perf_counter()
    configuration_started = perf_counter()
    configuration = {
        "valid": bool(profile.base_url and profile.account),
        "profile": profile.name,
    }
    configuration_ms = _elapsed_ms(configuration_started)

    credential_started = perf_counter()
    resolved = credential or resolve_credential(profile, required=False)
    credential_ms = _elapsed_ms(credential_started)
    timings = {
        "configuration": configuration_ms,
        "credentials": credential_ms,
        "connect": 0,
        "server": 0,
        "identity": 0,
    }
    authenticated = False
    identity: IdentitySummary | None = None
    capabilities = UNKNOWN_CAPABILITIES
    authentication: AuthenticationCheck | None = None
    backend_name: str | None = None

    if configuration["valid"]:
        runtime = ApplicationRuntime(
            profile,
            concurrency=concurrency,
            transport=transport,
            credential=resolved,
            session_vault=session_vault,
        )
        connect_started = perf_counter()
        try:
            async with runtime as application:
                timings["connect"] = _elapsed_ms(connect_started)
                server_started = perf_counter()
                server = await application.server_info()
                timings["server"] = _elapsed_ms(server_started)
                identity_started = perf_counter()
                identity = await application.identity()
                timings["identity"] = _elapsed_ms(identity_started)
                authenticated = True
                authentication = AuthenticationCheck.model_validate(
                    application.authentication.model_dump()
                )
                capabilities = application.capabilities
                backend_name = application.backend_name
        except AuthenticationError:
            if resolved.available:
                raise
            timings["connect"] = _elapsed_ms(connect_started)
            authentication = AuthenticationCheck()
            server_started = perf_counter()
            server = await probe(profile, transport=transport)
            timings["server"] = _elapsed_ms(server_started)
    else:
        server_started = perf_counter()
        server = await probe(profile, transport=transport)
        timings["server"] = _elapsed_ms(server_started)

    timings["total"] = _elapsed_ms(total_started)
    return DiagnosticReport(
        configuration=ConfigurationCheck(valid=bool(configuration["valid"]), profile=profile.name),
        credentials=CredentialCheck(available=resolved.available, source=resolved.source),
        authenticated=authenticated,
        identity=identity,
        capabilities=capabilities,
        server=server,
        authentication=authentication,
        backend=backend_name,
        timings_ms=DiagnosticTimings.model_validate(timings),
    )


__all__ = ["ApplicationRuntime", "diagnose"]
