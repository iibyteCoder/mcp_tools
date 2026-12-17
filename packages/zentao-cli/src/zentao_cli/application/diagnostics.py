"""Diagnostic report contracts and the one-shot doctor use case."""

from __future__ import annotations

from time import perf_counter

import httpx
from pydantic import Field

from zentao_cli.application.ports import (
    CredentialPort,
    CredentialResolverPort,
    ProbePort,
    RuntimeFactoryPort,
    SessionVaultPort,
)
from zentao_cli.domain import AuthenticationError, Profile
from zentao_cli.domain.access import (
    AuthenticationMethod,
    CredentialSource,
    DomainModel,
    IdentitySummary,
    ProbeResult,
)
from zentao_cli.domain.capabilities import UNKNOWN_CAPABILITIES, BackendCapabilities
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.domain.limits import DEFAULT_CONCURRENCY


class ConfigurationCheck(DomainModel):
    valid: bool
    profile: str


class CredentialCheck(DomainModel):
    available: bool
    source: CredentialSource


class AuthenticationCheck(DomainModel):
    method: AuthenticationMethod | None = None
    session_reused: bool = False
    session_age_seconds: int | None = None


class DiagnosticTimings(DomainModel):
    configuration: int = Field(ge=0)
    credentials: int = Field(ge=0)
    connect: int = Field(default=0, ge=0)
    server: int = Field(default=0, ge=0)
    identity: int = Field(default=0, ge=0)
    total: int = Field(ge=0)


class DiagnosticReport(DomainModel):
    configuration: ConfigurationCheck
    credentials: CredentialCheck
    authenticated: bool
    identity: IdentitySummary | None
    capabilities: BackendCapabilities = Field(default_factory=BackendCapabilities)
    server: ProbeResult
    authentication: AuthenticationCheck | None = None
    backend: str | None = None
    timings_ms: DiagnosticTimings

    def serialized(self) -> JsonObject:
        """Keep the diagnostic wire shape, including absent identity and probe nulls."""
        document = parse_json_object(self.model_dump(mode="json"))
        if self.backend is None:
            document.pop("backend")
        if self.authentication is None:
            document.pop("authentication")
        elif self.authentication.method is None:
            document["authentication"] = {"method": None, "session_reused": False}
        if not self.authenticated:
            document["capabilities"] = {}
        return document


class AuthenticationReport(DomainModel):
    authenticated: bool
    authentication: AuthenticationCheck
    backend: str
    account: str


class ServerReport(ProbeResult):
    capabilities: BackendCapabilities


class StoredCredential(DomainModel):
    stored: bool
    profile: str


def _elapsed_ms(started: float) -> int:
    return max(0, round((perf_counter() - started) * 1000))


async def diagnose(
    profile: Profile,
    *,
    runtime_factory: RuntimeFactoryPort,
    resolve_credential: CredentialResolverPort,
    probe: ProbePort,
    concurrency: int = DEFAULT_CONCURRENCY,
    credential: CredentialPort | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    session_vault: SessionVaultPort | None = None,
) -> DiagnosticReport:
    """Produce one complete diagnostic report without duplicate authentication probes.

    The concrete credential resolver, probe and runtime factory are injected by
    ``composition.py``; this module only owns the diagnostic use case.
    """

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
        runtime = runtime_factory(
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
