"""Proxy bypass normalisation keeps httpx client construction working."""

from __future__ import annotations

import httpx
import pytest

from zentao_cli.adapters.http_client import (
    create_client,
    normalize_bypass_environment,
    normalize_bypass_list,
)


def test_bracketed_ipv6_entries_are_unbracketed() -> None:
    assert normalize_bypass_list("localhost,127.0.0.1,::1,[::1]") == "localhost,127.0.0.1,::1"


def test_normalisation_is_idempotent() -> None:
    once = normalize_bypass_list("localhost,::1")

    assert normalize_bypass_list(once) == once


def test_non_ipv6_entries_are_preserved() -> None:
    normalized = normalize_bypass_list("*, .internal, 10.0.0.1, <local>")

    assert normalized == "*,.internal,10.0.0.1,<local>"


def test_blank_entries_are_dropped() -> None:
    assert normalize_bypass_list(" localhost , ,127.0.0.1 ") == "localhost,127.0.0.1"


def test_duplicate_entries_are_collapsed() -> None:
    assert normalize_bypass_list("localhost,localhost,[::1],::1") == "localhost,::1"


def test_environment_normalisation_reports_changed_names() -> None:
    environ = {"no_proxy": "localhost,[::1]"}

    assert normalize_bypass_environment(environ) == ("no_proxy",)
    assert environ["no_proxy"] == "localhost,::1"


def test_environment_normalisation_leaves_clean_values_untouched() -> None:
    environ = {"no_proxy": "localhost,127.0.0.1"}

    assert normalize_bypass_environment(environ) == ()
    assert environ == {"no_proxy": "localhost,127.0.0.1"}


def test_raw_client_cannot_parse_the_spelling_this_module_repairs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reverse proof of the defect; delete the shim once httpx learns this spelling."""
    monkeypatch.setenv("no_proxy", "localhost,[::1]")

    with pytest.raises(httpx.InvalidURL):
        httpx.AsyncClient(base_url="http://zentao.test/zentao/")


async def test_create_client_accepts_a_bare_ipv6_bypass_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("no_proxy", "localhost,::1,[::1],127.0.0.1")

    async with create_client(
        base_url="http://zentao.test/zentao/",
        timeout=5.0,
        verify=False,
    ) as client:
        assert str(client.base_url) == "http://zentao.test/zentao/"
