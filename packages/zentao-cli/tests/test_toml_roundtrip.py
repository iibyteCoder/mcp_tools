"""TOML round-trip contracts for profile persistence.

The profile file is shared user state: values may carry newlines, quotes and
Unicode, and keys written by a newer CLI (or another tool) must survive a save
that only touches known fields.  ``tomli-w`` handles serialization; these tests
pin the observable round-trip guarantees.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from zentao_cli.adapters.config import list_profiles, load_profile, save_profile
from zentao_cli.domain import Profile

UNICODE_ACCOUNT = '张"三" \\ 行\n第二行 \'单引号\''
UNKNOWN_NOTE = "未知键\n含\"双引号\"、'单引号'、反斜杠\\和换行"
UNKNOWN_TOP_NOTE = '顶层"未知键"\n第二行'
UNKNOWN_PROFILE_NOTE = '旧值"双引号"与\\反斜杠\n第二行'
INITIAL_CONFIG = (
    'default_profile = "本地"\n'
    'workspace_note = """顶层"未知键"\n第二行"""\n'
    "\n"
    '[profiles."本地"]\n'
    'base_url = "http://127.0.0.1:8090"\n'
    'account = "old"\n'
    'backend = "legacy"\n'
    "timeout = 30.0\n"
    "verify_tls = true\n"
    "unknown_profile_key = '''旧值\"双引号\"与\\反斜杠\n第二行'''\n"
    "\n"
    "[profiles.other]\n"
    'base_url = "http://other.test"\n'
    'account = "keep"\n'
    'backend = "auto"\n'
    "timeout = 5.5\n"
    "verify_tls = false\n"
    'other_unknown = ["a", "b"]\n'
    "\n"
    "[tooling]\n"
    'note = "记住"\n'
)


def _saved_profile(name: str, *, account: str, timeout: float = 30.0) -> Profile:
    return Profile(
        name=name,
        base_url="http://127.0.0.1:8090/zentao",
        account=account,
        backend="legacy",
        timeout=timeout,
        verify_tls=True,
    )


def test_round_trip_keeps_newlines_quotes_unicode_and_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(INITIAL_CONFIG, encoding="utf-8")
    initial = tomllib.loads(path.read_text(encoding="utf-8"))
    assert initial["workspace_note"] == UNKNOWN_TOP_NOTE
    assert initial["profiles"]["本地"]["unknown_profile_key"] == UNKNOWN_PROFILE_NOTE

    profile = _saved_profile("本地", account=UNICODE_ACCOUNT)
    save_profile(profile, make_default=True, path=path)

    assert load_profile(path=path) == profile
    assert list_profiles(path) == ["other", "本地"]

    document = tomllib.loads(path.read_text(encoding="utf-8"))
    assert document["default_profile"] == "本地"
    assert document["workspace_note"] == UNKNOWN_TOP_NOTE
    assert document["tooling"] == {"note": "记住"}
    assert document["profiles"]["本地"]["account"] == UNICODE_ACCOUNT
    assert document["profiles"]["本地"]["unknown_profile_key"] == UNKNOWN_PROFILE_NOTE
    assert document["profiles"]["other"]["other_unknown"] == ["a", "b"]

    # Saving a second profile must not disturb the first profile's unknown keys
    # or the unknown top-level keys.
    second = _saved_profile("新档", account=UNKNOWN_NOTE, timeout=12.5)
    save_profile(second, path=path)

    assert load_profile("新档", path=path) == second
    assert load_profile("本地", path=path) == profile
    reloaded = tomllib.loads(path.read_text(encoding="utf-8"))
    assert reloaded["workspace_note"] == UNKNOWN_TOP_NOTE
    assert reloaded["tooling"] == {"note": "记住"}
    assert reloaded["profiles"]["本地"]["unknown_profile_key"] == UNKNOWN_PROFILE_NOTE
    assert reloaded["profiles"]["新档"]["account"] == UNKNOWN_NOTE
    assert reloaded["profiles"]["other"]["other_unknown"] == ["a", "b"]


def test_save_without_make_default_preserves_existing_default_and_unknown_keys(
    tmp_path: Path,
) -> None:
    path = tmp_path / "config.toml"
    path.write_text(INITIAL_CONFIG, encoding="utf-8")

    save_profile(_saved_profile("other", account="updated", timeout=7.5), path=path)
    save_profile(_saved_profile("新档", account="新账号"), path=path)

    document = tomllib.loads(path.read_text(encoding="utf-8"))
    assert document["default_profile"] == "本地"
    assert document["workspace_note"] == UNKNOWN_TOP_NOTE
    assert document["profiles"]["other"]["account"] == "updated"
    assert document["profiles"]["other"]["timeout"] == 7.5
    assert document["profiles"]["other"]["other_unknown"] == ["a", "b"]
    assert document["profiles"]["新档"]["account"] == "新账号"


def test_new_config_round_trips_and_is_valid_toml(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "config.toml"
    profile = _saved_profile("默认", account=UNICODE_ACCOUNT, timeout=9)

    save_profile(profile, make_default=True, path=path)

    assert load_profile(path=path) == profile
    assert load_profile("默认", path=path) == profile
    assert list_profiles(path) == ["默认"]
    document = tomllib.loads(path.read_text(encoding="utf-8"))
    assert document["default_profile"] == "默认"
    assert document["profiles"]["默认"]["account"] == UNICODE_ACCOUNT
    assert "name" not in document["profiles"]["默认"]
