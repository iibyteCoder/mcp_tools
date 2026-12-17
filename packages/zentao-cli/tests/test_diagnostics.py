from __future__ import annotations

from collections import Counter

import httpx
import pytest

from zentao_cli.adapters.authentication import NullSessionVault
from zentao_cli.adapters.config import CredentialSource, ResolvedCredential
from zentao_cli.composition import access_service
from zentao_cli.domain import Profile


def test_response_boundary_preserves_nullable_identity_fields():
    from zentao_cli.domain import CommandResult, IdentitySummary
    from zentao_cli.security import sanitize_external

    result = CommandResult.success(
        "org.user.me", IdentitySummary(account="alice", display_name="Alice")
    )
    assert sanitize_external(result)["data"] == {
        "id": None,
        "account": "alice",
        "display_name": "Alice",
    }


def test_unauthenticated_report_preserves_nullable_wire_fields():
    from zentao_cli.application.diagnostics import DiagnosticReport

    report = DiagnosticReport.model_validate(
        {
            "configuration": {"valid": False, "profile": "default"},
            "credentials": {"available": False, "source": "missing"},
            "authenticated": False,
            "identity": None,
            "server": {"base_url": "", "backend": "unknown", "reachable": False},
            "timings_ms": {"configuration": 0, "credentials": 0, "total": 0},
        }
    )
    document = report.serialized()
    assert document["identity"] is None
    assert document["capabilities"] == {}
    assert "authentication" not in document
    assert "backend" not in document


@pytest.mark.asyncio
async def test_authenticated_doctor_uses_one_session_and_whitelisted_identity() -> None:
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        paths.append(request.url.path)
        if request.url.path.endswith("/api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"sid","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("/user-login.json"):
            return httpx.Response(200, json={"status": "success"})
        if request.url.path.endswith("/my-profile.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": (
                        '{"user":{"id":"7","account":"tester",'
                        '"realname":"测试用户","password":"hash","ip":"192.0.2.1"}}'
                    ),
                },
            )
        return httpx.Response(200, text='<script src="all.js?v=12.4.2"></script>')

    report = await access_service().diagnose(
        Profile(
            name="test",
            base_url="http://zentao.test/zentao",
            account="tester",
            backend="legacy",
        ),
        credential=ResolvedCredential("secret", CredentialSource.ENVIRONMENT),
        transport=httpx.MockTransport(handler),
        session_vault=NullSessionVault(),
    )

    assert report.credentials.model_dump(mode="json") == {
        "available": True,
        "source": "environment",
    }
    assert report.identity.model_dump(mode="json") == {
        "id": 7,
        "account": "tester",
        "display_name": "测试用户",
    }
    assert Counter(paths)["/zentao/api-getsessionid.json"] == 1
    assert report.authentication.model_dump(mode="json") == {
        "method": "password-login",
        "session_reused": False,
        "session_age_seconds": 0,
    }
    assert set(report.timings_ms.model_dump()) == {
        "configuration",
        "credentials",
        "connect",
        "server",
        "identity",
        "total",
    }
    assert all(value >= 0 for value in report.timings_ms.model_dump().values())
