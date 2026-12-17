"""User-private file cache for short-lived ZenTao Sessions.

The OS credential store is a scarce, per-user resource: Windows Credential
Manager stops accepting writes at a few hundred entries, and when it does the
``CredWrite`` failure surfaces as ``pywintypes.error`` instead of a
``keyring.errors.KeyringError``. Caching an unbounded set of Sessions there also
stopped passwords from being stored. Sessions therefore live in
``config_dir()/sessions/<fingerprint>.json``: passwords stay in the keyring,
Session material is cached in the user profile directory, and every cache
read/write failure degrades silently instead of failing the command.

Legacy keyring entries are still read once for compatibility: a Session found
there is copied into the file cache (lazy migration) without deleting the old
entry, because purging history is out of scope for this adapter.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from collections.abc import Generator
from contextlib import AbstractContextManager, contextmanager, suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import keyring
from filelock import FileLock
from filelock import Timeout as FileLockTimeout

from zentao_cli.adapters.config import config_dir
from zentao_cli.adapters.files import replace_with_retry
from zentao_cli.domain import ConfigurationError, Profile

SESSION_KEYRING_SERVICE = "zentao-cli/session"
SESSIONS_DIRECTORY = "sessions"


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


def _fingerprint(profile: Profile, backend: str) -> str:
    canonical = "\0".join((profile.base_url.rstrip("/").casefold(), profile.account, backend))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def encode_session(session: StoredSession) -> str:
    """Serialize one Session exactly as the legacy keyring entries stored it."""

    return json.dumps(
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


def decode_session(raw: str) -> StoredSession | None:
    """Parse one stored Session; a malformed payload is reported as absent."""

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
    except (KeyError, TypeError, ValueError):
        return None


def _sessions_dir() -> Path:
    return config_dir() / SESSIONS_DIRECTORY


def _session_path(profile: Profile, backend: str) -> Path:
    return _sessions_dir() / f"{_fingerprint(profile, backend)}.json"


@contextmanager
def session_lock(profile: Profile, backend: str) -> Generator[None, None, None]:
    """Serialize Session mutations per profile, degrading when locking is impossible.

    The lock is part of the Session cache, so an unusable lock directory must not
    fail the command: authentication still proceeds, only concurrent callers are
    no longer deduplicated. An acquired lock that times out keeps raising
    ``ConfigurationError`` because that is the caller-visible concurrency contract.
    """

    fingerprint = _fingerprint(profile, backend)
    lock_dir = config_dir() / "locks"
    handle: FileLock | None = None
    try:
        lock_dir.mkdir(parents=True, exist_ok=True)
        candidate = FileLock(
            lock_dir / f"session-{fingerprint}.lock",
            timeout=profile.timeout,
            preserve_lock_file=True,
        )
        candidate.acquire()
        handle = candidate
    except FileLockTimeout as error:
        raise ConfigurationError("等待禅道认证锁超时") from error
    except OSError:
        handle = None
    try:
        yield
    finally:
        if handle is not None:
            with suppress(OSError):
                handle.release()


def _write_atomic(path: Path, payload: str) -> None:
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".part", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "posix":
            os.chmod(temporary, 0o600)
        # Windows 的 os.chmod 只影响只读位、不表达 ACL，缓存目录的保护依赖
        # config_dir()（用户 profile 目录）默认只授予当前用户的 ACL。
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _prune_expired(directory: Path, now: datetime) -> None:
    """Drop cached Sessions that already expired; every failure is ignored."""

    try:
        candidates = list(directory.glob("*.json"))
    except OSError:
        return
    for candidate in candidates:
        try:
            session = decode_session(candidate.read_text(encoding="utf-8"))
            if session is not None and session.expires_at <= now:
                candidate.unlink()
        except OSError:
            continue


class FileSessionVault:
    """Cache Sessions in user-private files, reading legacy keyring entries once."""

    def locked(self, profile: Profile, backend: str) -> AbstractContextManager[None]:
        return session_lock(profile, backend)

    def load(self, profile: Profile, backend: str) -> StoredSession | None:
        cached = self._load_file(profile, backend)
        if cached is not None:
            return cached
        legacy = self._load_keyring(profile, backend)
        if legacy is not None and legacy.is_current(datetime.now(UTC)):
            # 惰性迁移：旧 keyring 条目读到即落文件；迁移失败不影响本次返回。
            self.store(profile, legacy)
        return legacy

    def store(self, profile: Profile, session: StoredSession) -> None:
        try:
            directory = _sessions_dir()
            directory.mkdir(parents=True, exist_ok=True)
            _prune_expired(directory, datetime.now(UTC))
            _write_atomic(_session_path(profile, session.backend), encode_session(session))
        except OSError:
            # 会话缓存只是加速手段：任何写入失败都降级处理，绝不逃逸成命令失败。
            return

    def delete(self, profile: Profile, backend: str) -> bool:
        removed = False
        with suppress(OSError):
            _session_path(profile, backend).unlink()
            removed = True
        with suppress(Exception):
            # 尽力清理旧 keyring 条目：异常类型不受 keyring 契约约束。
            keyring.delete_password(SESSION_KEYRING_SERVICE, _fingerprint(profile, backend))
            removed = True
        return removed

    @staticmethod
    def _load_file(profile: Profile, backend: str) -> StoredSession | None:
        try:
            raw = _session_path(profile, backend).read_text(encoding="utf-8")
        except OSError:
            return None
        return decode_session(raw)

    @staticmethod
    def _load_keyring(profile: Profile, backend: str) -> StoredSession | None:
        try:
            raw = keyring.get_password(SESSION_KEYRING_SERVICE, _fingerprint(profile, backend))
        except Exception:
            # 系统后端的异常类型不受 keyring 契约约束（Windows 凭据库写满时抛
            # pywintypes.error，不是 KeyringError 子类）。
            return None
        return decode_session(raw) if raw else None


__all__ = [
    "FileSessionVault",
    "SESSION_KEYRING_SERVICE",
    "SESSIONS_DIRECTORY",
    "StoredSession",
    "decode_session",
    "encode_session",
    "session_lock",
]
