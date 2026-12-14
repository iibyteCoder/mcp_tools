from __future__ import annotations

from zentao_cli.security import REDACTED, sanitize_external


def test_external_values_are_recursively_redacted_without_mutating_source() -> None:
    source = {
        "user": {
            "account": "tester",
            "passwordHash": "hash-value",
            "nested": [
                {"access_token": "token-value"},
                {"Set-Cookie": "zentaosid=session-value"},
            ],
        },
        "message": ("GET /api?zentaosid=session-value&name=ok\nAuthorization: Bearer bearer-value"),
    }

    safe = sanitize_external(source)

    assert safe == {
        "user": {
            "account": "tester",
            "passwordHash": REDACTED,
            "nested": [
                {"access_token": REDACTED},
                {"Set-Cookie": REDACTED},
            ],
        },
        "message": "GET /api?zentaosid=<redacted>&name=ok\nAuthorization: <redacted>",
    }
    assert source["user"]["passwordHash"] == "hash-value"


def test_business_keys_that_merely_contain_sensitive_fragments_are_preserved() -> None:
    value = {
        "authenticated": True,
        "tokenized_title": "normal",
        "session_count": 3,
        "build_key": "296",
    }

    assert sanitize_external(value) == value


def test_credential_shaped_string_values_are_redacted() -> None:
    safe = sanitize_external(
        {
            "message": "password=plain Bearer bearer-value session_id: session-value",
        }
    )

    assert safe["message"] == ("password=<redacted> Bearer <redacted> session_id: <redacted>")
