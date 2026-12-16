"""Profile and operating-system credential adapters."""

from __future__ import annotations

import os
import tempfile
import tomllib
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

import keyring
from platformdirs import user_config_path

from zentao_cli.domain import BackendName, ConfigurationError, Profile, normalize_base_url
from zentao_cli.domain.limits import DEFAULT_TIMEOUT

CONFIG_ENV = "ZENTAO_CONFIG_DIR"
PASSWORD_ENV = "ZENTAO_PASSWORD"
KEYRING_SERVICE = "zentao-cli"


class CredentialSource(StrEnum):
    ENVIRONMENT = "environment"
    KEYRING = "keyring"
    MISSING = "missing"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True, slots=True)
class ResolvedCredential:
    secret: str | None = field(repr=False)
    source: CredentialSource

    @property
    def available(self) -> bool:
        return bool(self.secret)


def config_dir() -> Path:
    override = os.environ.get(CONFIG_ENV)
    return Path(override).expanduser().resolve() if override else user_config_path("zentao-cli")


def config_path() -> Path:
    return config_dir() / "config.toml"


def _read_document(path: Path | None = None) -> dict[str, Any]:
    target = path or config_path()
    try:
        with target.open("rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return {"default_profile": "default", "profiles": {}}
    except tomllib.TOMLDecodeError as error:
        raise ConfigurationError(f"Invalid TOML in {target}: {error}") from error
    if not isinstance(data, dict):
        raise ConfigurationError(f"Configuration root must be a TOML table: {target}")
    return data


def load_profile(name: str | None = None, path: Path | None = None) -> Profile:
    document = _read_document(path)
    selected = name or str(document.get("default_profile") or "default")
    profiles = document.get("profiles", {})
    raw = profiles.get(selected, {}) if isinstance(profiles, dict) else {}
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Profile {selected!r} must be a TOML table")
    backend = str(raw.get("backend", BackendName.AUTO))
    try:
        parsed_backend = BackendName(backend)
    except ValueError as error:
        raise ConfigurationError(f"Unsupported backend {backend!r}") from error
    try:
        return Profile(
            name=selected,
            base_url=str(raw.get("base_url", "")),
            account=str(raw.get("account", "")),
            backend=parsed_backend,
            timeout=float(raw.get("timeout", DEFAULT_TIMEOUT)),
            verify_tls=bool(raw.get("verify_tls", True)),
        )
    except ValueError as error:
        raise ConfigurationError(f"配置档 {selected!r} 无效：{error}") from error


def list_profiles(path: Path | None = None) -> list[str]:
    profiles = _read_document(path).get("profiles", {})
    return sorted(str(name) for name in profiles) if isinstance(profiles, dict) else []


def _toml_string(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _serialize(document: dict[str, Any]) -> str:
    lines = [
        f"default_profile = {_toml_string(str(document.get('default_profile', 'default')))}",
        "",
    ]
    profiles = document.get("profiles", {})
    for name in sorted(profiles):
        raw = profiles[name]
        lines.append(f"[profiles.{_toml_string(str(name))}]")
        lines.append(f"base_url = {_toml_string(str(raw.get('base_url', '')))}")
        lines.append(f"account = {_toml_string(str(raw.get('account', '')))}")
        lines.append(f"backend = {_toml_string(str(raw.get('backend', BackendName.AUTO)))}")
        lines.append(f"timeout = {float(raw.get('timeout', DEFAULT_TIMEOUT))}")
        lines.append(f"verify_tls = {'true' if raw.get('verify_tls', True) else 'false'}")
        lines.append("")
    return "\n".join(lines)


def save_profile(profile: Profile, *, make_default: bool = False, path: Path | None = None) -> Path:
    try:
        BackendName(profile.backend)
    except ValueError as error:
        raise ConfigurationError(f"Unsupported backend {profile.backend!r}") from error
    if profile.timeout <= 0:
        raise ConfigurationError("Timeout must be greater than zero")
    target = path or config_path()
    document = _read_document(target)
    profiles = document.setdefault("profiles", {})
    if not isinstance(profiles, dict):
        raise ConfigurationError("profiles must be a TOML table")
    values = profile.model_dump(mode="json")
    values.pop("name")
    values["base_url"] = normalize_base_url(profile.base_url)
    profiles[profile.name] = values
    if make_default or not document.get("default_profile"):
        document["default_profile"] = profile.name
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix="config-", suffix=".toml", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(_serialize(document))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary_name, target)
    finally:
        Path(temporary_name).unlink(missing_ok=True)
    return target


def credential_key(profile: Profile) -> str:
    return f"{profile.name}:{profile.account}@{profile.base_url}"


def resolve_credential(profile: Profile, *, required: bool = True) -> ResolvedCredential:
    password = os.environ.get(PASSWORD_ENV)
    if password:
        return ResolvedCredential(password, CredentialSource.ENVIRONMENT)
    if profile.base_url and profile.account:
        try:
            password = keyring.get_password(KEYRING_SERVICE, credential_key(profile))
        except keyring.errors.KeyringError as error:
            if required:
                raise ConfigurationError("系统凭据存储不可用") from error
            return ResolvedCredential(None, CredentialSource.UNAVAILABLE)
        if password:
            return ResolvedCredential(password, CredentialSource.KEYRING)
    if required:
        raise ConfigurationError(
            f"No password available. Set {PASSWORD_ENV} or run 'zentao-cli system auth store'."
        )
    return ResolvedCredential(None, CredentialSource.MISSING)


def store_password(profile: Profile, password: str) -> None:
    if not profile.base_url or not profile.account:
        raise ConfigurationError("Configure base_url and account before storing a password")
    if not password:
        raise ConfigurationError("Password cannot be empty")
    keyring.set_password(KEYRING_SERVICE, credential_key(profile), password)


def clear_password(profile: Profile) -> bool:
    try:
        keyring.delete_password(KEYRING_SERVICE, credential_key(profile))
    except keyring.errors.PasswordDeleteError:
        return False
    return True


__all__ = [
    "PASSWORD_ENV",
    "CredentialSource",
    "Profile",
    "ResolvedCredential",
    "clear_password",
    "config_path",
    "list_profiles",
    "load_profile",
    "normalize_base_url",
    "resolve_credential",
    "save_profile",
    "store_password",
]
