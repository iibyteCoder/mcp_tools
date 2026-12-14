"""Diagnostic report contracts, including unauthenticated probe results."""

from pydantic import Field

from zentao_cli.adapters.config import CredentialSource
from zentao_cli.domain.access import AuthenticationMethod, DomainModel, IdentitySummary, ProbeResult
from zentao_cli.domain.capabilities import BackendCapabilities
from zentao_cli.domain.json import JsonObject, parse_json_object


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
