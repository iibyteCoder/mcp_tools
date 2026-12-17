"""Deep authentication module with secure, validated Legacy Session reuse."""

from __future__ import annotations

from collections.abc import Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import httpx
import keyring

from zentao_cli.adapters.config import clear_password, store_password
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.adapters.session_vault import (
    SESSION_KEYRING_SERVICE,
    FileSessionVault,
    StoredSession,
    _fingerprint,
    decode_session,
    encode_session,
    session_lock,
)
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

SESSION_TTL = timedelta(hours=8)


class SessionVault(Protocol):
    def locked(self, profile: Profile, backend: str) -> AbstractContextManager[None]: ...

    def load(self, profile: Profile, backend: str) -> StoredSession | None: ...
    def store(self, profile: Profile, session: StoredSession) -> None: ...
    def delete(self, profile: Profile, backend: str) -> bool: ...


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
    """Legacy read-compatible Session store that keeps entries in the OS Keyring.

    Session caching moved to :class:`FileSessionVault`; this adapter remains as the
    compatibility reader for entries written by earlier releases and as a test double.
    """

    @staticmethod
    def _key(profile: Profile, backend: str) -> str:
        return _fingerprint(profile, backend)

    def locked(self, profile: Profile, backend: str) -> AbstractContextManager[None]:
        return session_lock(profile, backend)

    def load(self, profile: Profile, backend: str) -> StoredSession | None:
        try:
            raw = keyring.get_password(SESSION_KEYRING_SERVICE, self._key(profile, backend))
        except Exception:
            # 系统后端抛出的异常类型不受 keyring 契约约束（Windows 凭据库写满时是
            # pywintypes.error，并非 KeyringError 子类）；缓存读取失败只能降级。
            return None
        if not raw:
            return None
        session = decode_session(raw)
        if session is None:
            self.delete(profile, backend)
        return session

    def store(self, profile: Profile, session: StoredSession) -> None:
        try:
            keyring.set_password(
                SESSION_KEYRING_SERVICE,
                self._key(profile, session.backend),
                encode_session(session),
            )
        except Exception:
            # 同上：缓存写入失败不得影响已经完成的登录。
            return

    def delete(self, profile: Profile, backend: str) -> bool:
        try:
            keyring.delete_password(SESSION_KEYRING_SERVICE, self._key(profile, backend))
        except Exception:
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


def build_session_vault() -> SessionVault:
    """Return the production Session cache: user-private files, keyring read-compat."""

    return FileSessionVault()


def store_authentication(profile: Profile, password: str) -> None:
    """Store a new password and invalidate every cached authenticated Session."""

    vault = build_session_vault()
    with vault.locked(profile, BackendState.LEGACY):
        store_password(profile, password)
        vault.delete(profile, BackendState.LEGACY)


def clear_authentication(profile: Profile) -> dict[str, bool]:
    """Clear both durable password and Session credentials for one profile."""

    vault = build_session_vault()
    with vault.locked(profile, BackendState.LEGACY):
        return {
            "credential_removed": clear_password(profile),
            "session_removed": vault.delete(profile, BackendState.LEGACY),
        }


__all__ = [
    "AuthenticationCoordinator",
    "AuthenticationOutcome",
    "FileSessionVault",
    "KeyringSessionVault",
    "NullSessionVault",
    "SessionVault",
    "StoredSession",
    "build_session_vault",
    "clear_authentication",
    "store_authentication",
]
