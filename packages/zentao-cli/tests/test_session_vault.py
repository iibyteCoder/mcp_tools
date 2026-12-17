"""Session cache behaviour: user-private files, keyring read-compat, degrade-only failures."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import keyring
import pytest

from zentao_cli.adapters import session_vault as session_vault_module
from zentao_cli.adapters.authentication import (
    FileSessionVault,
    StoredSession,
    build_session_vault,
    clear_authentication,
)
from zentao_cli.adapters.session_vault import SESSION_KEYRING_SERVICE, _fingerprint
from zentao_cli.domain import Profile

SESSION_ID = "session-id-must-survive-the-round-trip"


def _profile(account: str = "tester") -> Profile:
    return Profile(base_url="http://127.0.0.1/zentao", account=account, backend="legacy")


def _session(
    profile: Profile,
    *,
    session_id: str = SESSION_ID,
    expires_in: timedelta = timedelta(hours=1),
) -> StoredSession:
    now = datetime.now(UTC)
    return StoredSession(
        backend="legacy",
        account=profile.account,
        session_name="zentaosid",
        session_id=session_id,
        created_at=now,
        expires_at=now + expires_in,
    )


def _cached_path(root: Path, profile: Profile) -> Path:
    return root / "sessions" / f"{_fingerprint(profile, 'legacy')}.json"


@pytest.fixture
def config_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "config"
    monkeypatch.setenv("ZENTAO_CONFIG_DIR", str(root))
    return root


@pytest.fixture
def keyring_store(monkeypatch: pytest.MonkeyPatch) -> dict[tuple[str, str], str]:
    """Isolate every test from the real OS credential store."""

    store: dict[tuple[str, str], str] = {}

    def get_password(service: str, username: str) -> str | None:
        return store.get((service, username))

    def set_password(service: str, username: str, password: str) -> None:
        store[(service, username)] = password

    def delete_password(service: str, username: str) -> None:
        if (service, username) not in store:
            raise keyring.errors.PasswordDeleteError("credential does not exist")
        del store[(service, username)]

    monkeypatch.setattr(keyring, "get_password", get_password)
    monkeypatch.setattr(keyring, "set_password", set_password)
    monkeypatch.setattr(keyring, "delete_password", delete_password)
    return store


def test_default_vault_caches_the_session_in_a_user_private_file(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    session = _session(profile)
    vault = build_session_vault()

    assert isinstance(vault, FileSessionVault)
    with vault.locked(profile, "legacy"):
        vault.store(profile, session)

    assert not any(service == SESSION_KEYRING_SERVICE for service, _ in keyring_store)
    cached = _cached_path(config_root, profile)
    assert cached.is_file()
    payload = json.loads(cached.read_text(encoding="utf-8"))
    assert payload["session_id"] == SESSION_ID
    loaded = vault.load(profile, "legacy")
    assert loaded is not None
    assert loaded.session_id == SESSION_ID
    assert loaded.account == "tester"
    assert abs((loaded.expires_at - loaded.created_at) - timedelta(hours=1)) < timedelta(seconds=1)


def test_legacy_keyring_entry_is_read_and_lazily_migrated_to_a_file(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    now = datetime.now(UTC)
    legacy_payload = json.dumps(
        {
            "backend": "legacy",
            "account": "tester",
            "session_name": "zentaosid",
            "session_id": "legacy-session",
            "created_at": now.timestamp(),
            "expires_at": (now + timedelta(hours=1)).timestamp(),
        },
        separators=(",", ":"),
    )
    legacy_key = (SESSION_KEYRING_SERVICE, _fingerprint(profile, "legacy"))
    keyring_store[legacy_key] = legacy_payload
    vault = FileSessionVault()

    loaded = vault.load(profile, "legacy")

    assert loaded is not None
    assert loaded.session_id == "legacy-session"
    migrated = _cached_path(config_root, profile)
    assert migrated.is_file()
    assert json.loads(migrated.read_text(encoding="utf-8"))["session_id"] == "legacy-session"
    # 迁移不写 keyring，也不删除旧条目（历史清理不在本适配器职责内）。
    assert keyring_store[legacy_key] == legacy_payload
    # 迁移完成后以文件为准。
    migrated.write_text(legacy_payload.replace("legacy-session", "file-wins"), encoding="utf-8")
    preferred = vault.load(profile, "legacy")
    assert preferred is not None and preferred.session_id == "file-wins"


def test_expired_legacy_entry_is_returned_but_not_migrated(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    now = datetime.now(UTC)
    keyring_store[(SESSION_KEYRING_SERVICE, _fingerprint(profile, "legacy"))] = json.dumps(
        {
            "backend": "legacy",
            "account": "tester",
            "session_name": "zentaosid",
            "session_id": "stale-session",
            "created_at": (now - timedelta(hours=9)).timestamp(),
            "expires_at": (now - timedelta(hours=1)).timestamp(),
        },
        separators=(",", ":"),
    )

    loaded = FileSessionVault().load(profile, "legacy")

    assert loaded is not None and loaded.session_id == "stale-session"
    assert not _cached_path(config_root, profile).exists()


def test_corrupt_session_file_loads_as_absent(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    cached = _cached_path(config_root, profile)
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_text("{not-json", encoding="utf-8")

    assert FileSessionVault().load(profile, "legacy") is None


def test_corrupt_legacy_keyring_entry_loads_as_absent(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    keyring_store[(SESSION_KEYRING_SERVICE, _fingerprint(profile, "legacy"))] = "{not-json"

    assert FileSessionVault().load(profile, "legacy") is None


def test_store_degrades_when_the_atomic_replace_fails(
    config_root: Path,
    keyring_store: dict[tuple[str, str], str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def failing_replace(source: Path, destination: Path) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(session_vault_module, "replace_with_retry", failing_replace)
    profile = _profile()

    FileSessionVault().store(profile, _session(profile))

    sessions = config_root / "sessions"
    assert not _cached_path(config_root, profile).exists()
    assert list(sessions.glob("*.part")) == []


def test_store_degrades_when_the_cache_directory_is_unusable(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    sessions = config_root / "sessions"
    sessions.parent.mkdir(parents=True, exist_ok=True)
    sessions.write_text("blocked", encoding="utf-8")

    FileSessionVault().store(profile, _session(profile))

    assert sessions.is_file()
    assert FileSessionVault().load(profile, "legacy") is None


def test_lock_degrades_when_the_lock_directory_is_unusable(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    locks = config_root / "locks"
    locks.parent.mkdir(parents=True, exist_ok=True)
    locks.write_text("blocked", encoding="utf-8")
    vault = FileSessionVault()

    with vault.locked(profile, "legacy"):
        vault.store(profile, _session(profile))

    assert _cached_path(config_root, profile).is_file()


def test_store_prunes_expired_session_files(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    expired_profile = _profile(account="expired")
    vault = FileSessionVault()
    vault.store(expired_profile, _session(expired_profile, expires_in=timedelta(hours=-1)))
    expired_path = _cached_path(config_root, expired_profile)
    assert expired_path.is_file()

    current_profile = _profile()
    vault.store(current_profile, _session(current_profile))

    assert not expired_path.exists()
    assert _cached_path(config_root, current_profile).is_file()


def test_delete_removes_the_file_and_the_legacy_keyring_entry(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    vault = FileSessionVault()
    vault.store(profile, _session(profile))
    legacy_key = (SESSION_KEYRING_SERVICE, _fingerprint(profile, "legacy"))
    keyring_store[legacy_key] = "legacy"

    assert vault.delete(profile, "legacy") is True

    assert not _cached_path(config_root, profile).exists()
    assert legacy_key not in keyring_store
    assert vault.delete(profile, "legacy") is False


def test_clear_authentication_removes_the_cached_session_file(
    config_root: Path, keyring_store: dict[tuple[str, str], str]
) -> None:
    profile = _profile()
    FileSessionVault().store(profile, _session(profile))

    result = clear_authentication(profile)

    assert result["session_removed"] is True
    assert result["credential_removed"] is False
    assert not _cached_path(config_root, profile).exists()
