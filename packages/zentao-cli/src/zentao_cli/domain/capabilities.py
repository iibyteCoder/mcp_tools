"""Backend capability discovery model."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from .access import BackendName, DomainModel


class BackendCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    identity: bool = False
    catalog: bool = False
    bug_read: bool = False
    file_read: bool = False
    bug_workflow: bool = False
    raw_read: bool = False
    build_catalog: bool = False


__all__ = [
    "BackendCapabilities",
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
