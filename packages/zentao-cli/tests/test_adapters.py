from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from zentao_cli.adapters.config import CredentialSource, resolve_credential
from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.adapters.http import decode_json, decode_legacy_envelope, raise_http
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    CommandError,
    Profile,
    SessionExpiredError,
)
from zentao_cli.modules.bugs.adapters.legacy import LegacyBugAdapter
from zentao_cli.modules.bugs.adapters.rest import RestBugAdapter
from zentao_cli.modules.catalog.adapters.legacy import LegacyCatalogAdapter


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, request=httpx.Request("GET", "http://zentao.test/bug-view-1.json")),
        httpx.Response(
            302,
            headers={"location": "/zentao/user-login.html"},
            request=httpx.Request("GET", "http://zentao.test/bug-view-1.json"),
        ),
    ],
)
def test_authenticated_http_failures_report_expired_session(response: httpx.Response) -> None:
    with pytest.raises(SessionExpiredError):
        raise_http(response)


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(
            200,
            json={"status": "fail", "reason": "login required"},
            request=httpx.Request("GET", "http://zentao.test/bug-view-1.json"),
        ),
        httpx.Response(
            200,
            text=(
                '<form action="user-login.html"><input name="account">'
                '<input name="password"></form>'
            ),
            headers={"content-type": "text/html"},
            request=httpx.Request("GET", "http://zentao.test/bug-view-1.json"),
        ),
    ],
)
def test_legacy_login_responses_report_expired_session(response: httpx.Response) -> None:
    with pytest.raises(SessionExpiredError):
        decode_legacy_envelope(response)


def test_non_authentication_vendor_failure_remains_api_error() -> None:
    response = httpx.Response(
        200,
        json={"status": "fail", "reason": "bug not found"},
        request=httpx.Request("GET", "http://zentao.test/bug-view-1.json"),
    )

    with pytest.raises(ApiError) as raised:
        decode_legacy_envelope(response)

    assert not isinstance(raised.value, AuthenticationError)


def test_forbidden_response_without_login_signal_remains_api_error() -> None:
    response = httpx.Response(
        403,
        request=httpx.Request("GET", "http://zentao.test/bug-view-1.json"),
    )

    with pytest.raises(ApiError) as raised:
        raise_http(response)

    assert not isinstance(raised.value, AuthenticationError)


def test_atomic_json_file_is_a_sanitized_external_sink(tmp_path: Path) -> None:
    target = tmp_path / "result.json"

    write_json_atomic(target, {"account": "tester", "passwordHash": "hash"})

    assert json.loads(target.read_text(encoding="utf-8")) == {
        "account": "tester",
        "passwordHash": "<redacted>",
    }


@pytest.mark.asyncio
async def test_legacy_resolve_uses_only_specific_route_and_whitelisted_form() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"status": "success", "data": "{}"})

    async with httpx.AsyncClient(
        base_url="http://zentao.test/zentao/",
        transport=httpx.MockTransport(handler),
    ) as http:
        backend = LegacySessionBackend(http)
        backend.session_id = "session-secret"
        await LegacyBugAdapter(backend).resolve_bug(
            70455,
            {
                "resolution": "fixed",
                "resolvedBuild": "trunk",
                "assignedTo": "alice",
                "comment": "修复完成",
            },
        )

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url.path.endswith("/bug-resolve-70455.json")
    assert request.headers["content-type"] == "application/x-www-form-urlencoded; charset=UTF-8"
    assert parse_qs(request.content.decode()) == {
        "resolution": ["fixed"],
        "resolvedBuild": ["trunk"],
        "assignedTo": ["alice"],
        "comment": ["修复完成"],
    }


@pytest.mark.asyncio
async def test_legacy_resolve_rejects_non_whitelist_field_before_network() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500)

    async with httpx.AsyncClient(
        base_url="http://zentao.test/zentao/",
        transport=httpx.MockTransport(handler),
    ) as http:
        backend = LegacySessionBackend(http)
        with pytest.raises(CommandError) as raised:
            await LegacyBugAdapter(backend).resolve_bug(
                70455, {"resolution": "fixed", "admin": "1"}
            )

    assert raised.value.code == "WRITE_FIELD_NOT_ALLOWED"
    assert requests == []


@pytest.mark.asyncio
async def test_legacy_assign_posts_only_stable_account_to_assign_route() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, text="<script>parent.location.reload()</script>")

    async with httpx.AsyncClient(
        base_url="http://zentao.test/zentao/",
        transport=httpx.MockTransport(handler),
    ) as http:
        backend = LegacySessionBackend(http)
        backend.session_id = "session-secret"
        result = await LegacyBugAdapter(backend).assign_bug(73882, "songmd")

    assert result == {"accepted": True}
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url.path.endswith("/bug-assignTo-73882.json")
    assert parse_qs(request.content.decode()) == {"assignedTo": ["songmd"]}


@pytest.mark.asyncio
async def test_legacy_assign_rejects_vendor_failure_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        del request
        return httpx.Response(
            200,
            json={"status": "fail", "message": "permission denied"},
        )

    async with httpx.AsyncClient(
        base_url="http://zentao.test/zentao/",
        transport=httpx.MockTransport(handler),
    ) as http:
        backend = LegacySessionBackend(http)
        with pytest.raises(ApiError, match="permission denied"):
            await LegacyBugAdapter(backend).assign_bug(73882, "songmd")


@pytest.mark.asyncio
async def test_legacy_build_catalog_uses_read_only_scope_routes() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            json={"status": "success", "data": '{"builds":{"296":"v1.1.1"}}'},
        )

    async with httpx.AsyncClient(
        base_url="http://zentao.test/zentao/",
        transport=httpx.MockTransport(handler),
    ) as http:
        backend = LegacySessionBackend(http)
        project = await LegacyCatalogAdapter(backend).builds(project_id=494, product_id=None)
        await LegacyCatalogAdapter(backend).builds(project_id=None, product_id=62)

    assert project["builds"] == {"296": "v1.1.1"}
    assert [request.method for request in requests] == ["GET", "GET"]
    assert requests[0].url.path.endswith("/project-build-494.json")
    assert requests[1].url.path.endswith("/build-browse-62-all-all.json")


@pytest.mark.asyncio
async def test_rest_v1_reports_workflow_capability_unavailable_without_network() -> None:
    async with httpx.AsyncClient(base_url="http://zentao.test/") as http:
        backend = RestV1Backend(http)
        with pytest.raises(CommandError) as raised:
            await RestBugAdapter(backend).resolve_bug(70455, {"resolution": "fixed"})

    assert backend.capabilities.bug_workflow is False
    assert raised.value.code == "CAPABILITY_UNAVAILABLE"


def test_legacy_capabilities_cover_all_ports() -> None:
    assert LegacySessionBackend.capabilities.model_dump() == {
        "identity": True,
        "catalog": True,
        "bug_read": True,
        "file_read": True,
        "bug_workflow": True,
        "raw_read": True,
        "build_catalog": True,
    }


def test_credential_source_is_exact_without_exposing_secret(monkeypatch) -> None:
    profile = Profile(
        name="test",
        base_url="http://zentao.test/zentao",
        account="tester",
    )
    monkeypatch.delenv("ZENTAO_PASSWORD", raising=False)
    monkeypatch.setattr("keyring.get_password", lambda *args: "keyring-secret")

    keyring_credential = resolve_credential(profile, required=False)
    monkeypatch.setenv("ZENTAO_PASSWORD", "environment-secret")
    environment_credential = resolve_credential(profile, required=False)

    assert keyring_credential.source is CredentialSource.KEYRING
    assert keyring_credential.available is True
    assert environment_credential.source is CredentialSource.ENVIRONMENT
    assert environment_credential.available is True
    assert "secret" not in repr(keyring_credential)


def test_json_decoder_preserves_utf8_chinese_despite_wrong_charset_header() -> None:
    response = httpx.Response(
        200,
        content='{"name":"版本一"}'.encode(),
        headers={"content-type": "application/json; charset=iso-8859-1"},
    )

    assert decode_json(response) == {"name": "版本一"}


def test_json_decoder_uses_declared_gb18030_for_legacy_json() -> None:
    response = httpx.Response(
        200,
        content='{"title":"中文标题","comment":"修复完成"}'.encode("gb18030"),
        headers={"content-type": "text/html; Language=zh-cn; charset=gb18030"},
        request=httpx.Request("GET", "http://zentao.test/bug-view-70455.json"),
    )

    assert decode_json(response) == {"title": "中文标题", "comment": "修复完成"}
