"""Deep authentication module with secure, validated Legacy Session reuse."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
import keyring
from filelock import FileLock
from filelock import Timeout as FileLockTimeout

from zentao_cli.adapters.config import clear_password, config_dir, store_password
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    AuthenticationMethod,
    AuthenticationState,
    BackendState,
    ConfigurationError,
    IdentitySummary,
    Profile,
)

SESSION_KEYRING_SERVICE = "zentao-cli/session"
SESSION_TTL = timedelta(hours=8)


@dataclass(frozen=True, slots=True)
class StoredSession:
    backend: str
    account: str
    session_name: str = field(repr=False)
    session_id: str = field(repr=False)
    created_at: datetime
    expires_at: datetime

    def is_current(self, now: datetime) -> bool:
        return bool(self.session_id) and self.created_at <= now < self.expires_at


class SessionVault(Protocol):
    def locked(self, profile: Profile, backend: str) -> AbstractContextManager[None]: ...

    def load(self, profile: Profile, backend: str) -> StoredSession | None: ...
    def store(self, profile: Profile, session: StoredSession) -> None: ...
    def delete(self, profile: Profile, backend: str) -> bool: ...


def _fingerprint(profile: Profile, backend: str) -> str:
    canonical = "\0".join((profile.base_url.rstrip("/").casefold(), profile.account, backend))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class NullSessionVault:
    """Stateless adapter for callers that do not opt into persistent authentication."""

    @contextmanager
    def locked(self, profile: Profile, backend: str) -> Generator[None, None, None]:
        del profile, backend
        yield

    def load(self, profile: Profile, backend: str) -> None:
        del profile, backend
        return None

    def store(self, profile: Profile, session: StoredSession) -> None:
        del profile, session

    def delete(self, profile: Profile, backend: str) -> bool:
        del profile, backend
        return False


class KeyringSessionVault:
    """Persist Session credentials in the OS Keyring under a profile fingerprint."""

    @staticmethod
    def _key(profile: Profile, backend: str) -> str:
        return _fingerprint(profile, backend)

    @contextmanager
    def locked(self, profile: Profile, backend: str) -> Generator[None, None, None]:
        fingerprint = self._key(profile, backend)
        lock_dir = config_dir() / "locks"
        lock_dir.mkdir(parents=True, exist_ok=True)
        try:
            with FileLock(
                lock_dir / f"session-{fingerprint}.lock",
                timeout=profile.timeout,
                preserve_lock_file=True,
            ):
                yield
        except FileLockTimeout as error:
            raise ConfigurationError("等待禅道认证锁超时") from error

    def load(self, profile: Profile, backend: str) -> StoredSession | None:
        try:
            raw = keyring.get_password(SESSION_KEYRING_SERVICE, self._key(profile, backend))
        except keyring.errors.KeyringError:
            return None
        if not raw:
            return None
        try:
            value = json.loads(raw)
            return StoredSession(
                backend=str(value["backend"]),
                account=str(value["account"]),
                session_name=str(value["session_name"]),
                session_id=str(value["session_id"]),
                created_at=datetime.fromtimestamp(float(value["created_at"]), UTC),
                expires_at=datetime.fromtimestamp(float(value["expires_at"]), UTC),
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            self.delete(profile, backend)
            return None

    def store(self, profile: Profile, session: StoredSession) -> None:
        value = json.dumps(
            {
                "backend": session.backend,
                "account": session.account,
                "session_name": session.session_name,
                "session_id": session.session_id,
                "created_at": session.created_at.timestamp(),
                "expires_at": session.expires_at.timestamp(),
            },
            separators=(",", ":"),
        )
        try:
            keyring.set_password(
                SESSION_KEYRING_SERVICE,
                self._key(profile, session.backend),
                value,
            )
        except keyring.errors.KeyringError:
            return

    def delete(self, profile: Profile, backend: str) -> bool:
        try:
            keyring.delete_password(SESSION_KEYRING_SERVICE, self._key(profile, backend))
        except (keyring.errors.KeyringError, keyring.errors.PasswordDeleteError):
            return False
        return True


@dataclass(frozen=True, slots=True)
class AuthenticationOutcome:
    backend: BackendPort
    identity: IdentitySummary
    state: AuthenticationState


def _identity(data: Mapping[str, Any], expected_account: str) -> IdentitySummary:
    nested_user = data.get("user")
    if isinstance(nested_user, Mapping):
        raw = nested_user
    elif data.get("account") not in (None, ""):
        raw = data
    else:
        raise AuthenticationError("身份响应中缺少明确的 user 或 account")
    account = str(raw.get("account") or "")
    if not account:
        raise AuthenticationError("身份响应中缺少账号")
    if account != expected_account:
        raise AuthenticationError("缓存 Session 所属账号与当前配置不匹配")
    identifier: int | str | None
    try:
        identifier = int(raw["id"]) if raw.get("id") not in (None, "") else None
    except (TypeError, ValueError):
        identifier = str(raw.get("id") or "") or None
    return IdentitySummary(
        id=identifier,
        account=account,
        display_name=str(raw.get("realname") or raw.get("name") or account),
    )


class AuthenticationCoordinator:
    """Select a backend and hide Session restore, validation, refresh, and persistence."""

    def __init__(self, vault: SessionVault | None = None) -> None:
        self._vault = vault or NullSessionVault()

    async def connect(
        self,
        profile: Profile,
        password: str | None,
        http: httpx.AsyncClient,
        candidates: Sequence[type[LegacySessionBackend] | type[RestV1Backend]],
        *,
        force_legacy_refresh: bool = False,
    ) -> AuthenticationOutcome:
        failures: list[str] = []
        for backend_type in candidates:
            backend = backend_type(http)
            try:
                if isinstance(backend, LegacySessionBackend):
                    return await self._connect_legacy(
                        profile,
                        password,
                        backend,
                        force_refresh=force_legacy_refresh,
                    )
                if not password:
                    raise ConfigurationError("没有可用密码，且当前后端不支持 Session 复用")
                await backend.authenticate(profile.account, password)
                identity = _identity(await backend.profile(), profile.account)
                return AuthenticationOutcome(
                    backend,
                    identity,
                    AuthenticationState(
                        method=AuthenticationMethod.PASSWORD_LOGIN,
                        session_reused=False,
                    ),
                )
            except (ApiError, AuthenticationError, ConfigurationError, httpx.HTTPError) as error:
                failures.append(f"{backend.name}: {error}")
        raise AuthenticationError("没有可用的禅道认证后端（" + "; ".join(failures) + "）")

    async def _connect_legacy(
        self,
        profile: Profile,
        password: str | None,
        backend: LegacySessionBackend,
        *,
        force_refresh: bool = False,
    ) -> AuthenticationOutcome:
        with self._vault.locked(profile, backend.name):
            now = datetime.now(UTC)
            cached = self._vault.load(profile, backend.name)
            if force_refresh and cached:
                self._vault.delete(profile, backend.name)
                cached = None
            if cached and cached.account == profile.account and cached.is_current(now):
                backend.resume_session(cached.session_name, cached.session_id)
                try:
                    identity = _identity(await backend.profile(), profile.account)
                except (ApiError, AuthenticationError):
                    self._vault.delete(profile, backend.name)
                else:
                    age = max(0, int((now - cached.created_at).total_seconds()))
                    return AuthenticationOutcome(
                        backend,
                        identity,
                        AuthenticationState(
                            method=AuthenticationMethod.CACHED_SESSION,
                            session_reused=True,
                            session_age_seconds=age,
                        ),
                    )
            elif cached:
                self._vault.delete(profile, backend.name)

            if not password:
                raise ConfigurationError("没有可用密码，且缓存 Session 不可用")
            await backend.authenticate(profile.account, password)
            identity = _identity(await backend.profile(), profile.account)
            session_name, session_id = backend.session_material()
            created_at = datetime.now(UTC)
            self._vault.store(
                profile,
                StoredSession(
                    backend=backend.name,
                    account=profile.account,
                    session_name=session_name,
                    session_id=session_id,
                    created_at=created_at,
                    expires_at=created_at + SESSION_TTL,
                ),
            )
            return AuthenticationOutcome(
                backend,
                identity,
                AuthenticationState(
                    method=AuthenticationMethod.PASSWORD_LOGIN,
                    session_reused=False,
                    session_age_seconds=0,
                ),
            )


def store_authentication(profile: Profile, password: str) -> None:
    """Store a new password and invalidate every cached authenticated Session."""

    vault = KeyringSessionVault()
    with vault.locked(profile, BackendState.LEGACY):
        store_password(profile, password)
        vault.delete(profile, BackendState.LEGACY)


def clear_authentication(profile: Profile) -> dict[str, bool]:
    """Clear both durable password and Session credentials for one profile."""

    vault = KeyringSessionVault()
    with vault.locked(profile, BackendState.LEGACY):
        return {
            "credential_removed": clear_password(profile),
            "session_removed": vault.delete(profile, BackendState.LEGACY),
        }


__all__ = [
    "AuthenticationCoordinator",
    "AuthenticationOutcome",
    "KeyringSessionVault",
    "NullSessionVault",
    "SessionVault",
    "StoredSession",
    "clear_authentication",
    "store_authentication",
]
