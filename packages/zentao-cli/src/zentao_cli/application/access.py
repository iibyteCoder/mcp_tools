"""Credential, probe and diagnostic use cases over injected ports."""

from __future__ import annotations

import httpx

from zentao_cli.application.diagnostics import (
    AuthenticationCheck,
    AuthenticationReport,
    DiagnosticReport,
    ServerReport,
    StoredCredential,
)
from zentao_cli.application.diagnostics import diagnose as run_diagnosis
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.application.ports import (
    CredentialPort,
    CredentialResolverPort,
    CredentialStorePort,
    ProbePort,
    RuntimeFactoryPort,
    SessionVaultPort,
)
from zentao_cli.domain import Profile
from zentao_cli.domain.capabilities import capabilities_for_backend
from zentao_cli.domain.limits import DEFAULT_CONCURRENCY


class AccessService:
    """Authentication, probe and doctor use cases wired by composition."""

    def __init__(
        self,
        *,
        credentials: CredentialStorePort,
        probe: ProbePort,
        runtime_factory: RuntimeFactoryPort,
        resolve_credential: CredentialResolverPort,
    ) -> None:
        self._credentials = credentials
        self._probe = probe
        self._runtime_factory = runtime_factory
        self._resolve_credential = resolve_credential

    def store_credential(self, profile: Profile, password: str) -> StoredCredential:
        self._credentials.store(profile, password)
        return StoredCredential(stored=True, profile=profile.name)

    def clear_credentials(self, profile: Profile) -> dict[str, bool]:
        return self._credentials.clear(profile)

    async def probe(self, profile: Profile) -> ServerReport:
        result = await self._probe(profile)
        return ServerReport(
            base_url=result.base_url,
            backend=result.backend,
            reachable=result.reachable,
            version=result.version,
            detail=result.detail,
            capabilities=capabilities_for_backend(result.backend),
        )

    async def diagnose(
        self,
        profile: Profile,
        *,
        concurrency: int = DEFAULT_CONCURRENCY,
        credential: CredentialPort | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        session_vault: SessionVaultPort | None = None,
    ) -> DiagnosticReport:
        return await run_diagnosis(
            profile,
            runtime_factory=self._runtime_factory,
            resolve_credential=self._resolve_credential,
            probe=self._probe,
            concurrency=concurrency,
            credential=credential,
            transport=transport,
            session_vault=session_vault,
        )


def authentication_report(application: ZentaoApplication, *, account: str) -> AuthenticationReport:
    """Project the authenticated runtime state into the ``auth check`` wire report."""

    return AuthenticationReport(
        authenticated=True,
        authentication=AuthenticationCheck.model_validate(application.authentication.model_dump()),
        backend=application.backend_name,
        account=account,
    )


__all__ = ["AccessService", "authentication_report"]
