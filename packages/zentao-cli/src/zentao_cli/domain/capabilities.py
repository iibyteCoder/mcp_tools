"""Backend capability discovery model and the single backend capability matrix."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from .access import BackendName, BackendState, DomainModel


class BackendCapabilities(BaseModel):
    """What a backend can actually do; every field is a hard capability claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    identity: bool = False
    catalog: bool = False
    bug_read: bool = False
    file_read: bool = False
    bug_workflow: bool = False
    raw_read: bool = False
    build_catalog: bool = False


# The only place a capability matrix is constructed. Adapters, diagnostics and
# presentation reference these constants instead of building their own copy.
LEGACY_CAPABILITIES = BackendCapabilities(
    identity=True,
    catalog=True,
    bug_read=True,
    file_read=True,
    bug_workflow=True,
    raw_read=True,
    build_catalog=True,
)

REST_CAPABILITIES = BackendCapabilities(
    identity=True,
    catalog=True,
    bug_read=True,
    file_read=True,
    bug_workflow=False,
    raw_read=True,
    build_catalog=True,
)

# A peer that was never probed, or could not be reached, claims nothing.
UNKNOWN_CAPABILITIES = BackendCapabilities()

# Configured `BackendName`s and probed `BackendState`s share the same wire values.
_CAPABILITIES_BY_BACKEND: dict[str, BackendCapabilities] = {
    BackendName.LEGACY.value: LEGACY_CAPABILITIES,
    BackendName.REST_V1.value: REST_CAPABILITIES,
}


def capabilities_for_backend(backend: BackendState | BackendName | str) -> BackendCapabilities:
    """Map a configured backend name or a probed backend state to its matrix."""

    return _CAPABILITIES_BY_BACKEND.get(backend, UNKNOWN_CAPABILITIES)


__all__ = [
    "BackendCapabilities",
    "LEGACY_CAPABILITIES",
    "REST_CAPABILITIES",
    "UNKNOWN_CAPABILITIES",
    "capabilities_for_backend",
    "OperationCapability",
    "Permission",
    "ServerSupport",
    "Verification",
]


class ServerSupport(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"


class Permission(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"
    UNKNOWN = "unknown"


class Verification(StrEnum):
    CONTROLLED_TESTS = "controlled-tests"
    LIVE_VERIFIED = "live-verified"
    UNVERIFIED = "unverified"


class OperationCapability(DomainModel):
    operation: str = Field(min_length=1)
    implemented: bool = True
    backends: tuple[BackendName, ...]
    server_support: ServerSupport = ServerSupport.UNKNOWN
    permission: Permission = Permission.UNKNOWN
    verification: Verification = Verification.CONTROLLED_TESTS
    limits: dict[str, JsonValue] = Field(default_factory=dict)
