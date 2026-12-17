"""Connection profile and probe domain models."""

from __future__ import annotations

import re
from enum import StrEnum
from urllib.parse import urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import ConfigurationError
from .limits import DEFAULT_TIMEOUT


class DomainModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def normalize_base_url(value: str) -> str:
    raw = value.strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = f"http://{raw}"
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ConfigurationError(f"无效的禅道地址：{value}")
    path = parts.path.rstrip("/")
    path = re.sub(r"/(?:user-login(?:\.[a-z]+)?|api\.php(?:/.*)?)$", "", path)
    return urlunsplit((parts.scheme, parts.netloc, path, "", "")).rstrip("/")


class BackendName(StrEnum):
    """The backend a profile asks for; `auto` lets the CLI probe both."""

    AUTO = "auto"
    LEGACY = "legacy"
    REST_V1 = "rest-v1"


class BackendState(StrEnum):
    """The backend a probe or connection actually found; never configured."""

    UNKNOWN = "unknown"
    LEGACY = "legacy"
    REST_V1 = "rest-v1"
    DISCONNECTED = "disconnected"


class AuthenticationMethod(StrEnum):
    PASSWORD_LOGIN = "password-login"
    CACHED_SESSION = "cached-session"


class AuthenticationState(DomainModel):
    method: AuthenticationMethod
    session_reused: bool
    session_age_seconds: int | None = None


class CredentialSource(StrEnum):
    """Where a password for one profile was resolved from."""

    ENVIRONMENT = "environment"
    KEYRING = "keyring"
    MISSING = "missing"
    UNAVAILABLE = "unavailable"


class Profile(DomainModel):
    name: str = "default"
    base_url: str = ""
    account: str = ""
    backend: BackendName = BackendName.AUTO
    timeout: float = Field(default=DEFAULT_TIMEOUT, gt=0)
    verify_tls: bool = True

    @field_validator("base_url")
    @classmethod
    def normalize_url(cls, value: str) -> str:
        return normalize_base_url(value)


class ProbeResult(DomainModel):
    base_url: str
    backend: BackendState
    reachable: bool
    version: str | None = None
    detail: str | None = None


class IdentitySummary(DomainModel):
    id: int | str | None = None
    account: str
    display_name: str


__all__ = [
    "AuthenticationMethod",
    "AuthenticationState",
    "BackendName",
    "BackendState",
    "CredentialSource",
    "DomainModel",
    "IdentitySummary",
    "ProbeResult",
    "Profile",
    "normalize_base_url",
]
