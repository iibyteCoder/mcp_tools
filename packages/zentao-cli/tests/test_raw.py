from __future__ import annotations

import pytest

from zentao_cli.application.raw import shape_raw
from zentao_cli.domain import CommandError


def test_raw_summary_is_bounded_and_does_not_include_values() -> None:
    result = shape_raw(
        {"builds": {"296": "v1.1.1"}, "users": [1, 2], "password": "hash"},
        view="summary",
    )

    assert result.model_dump(mode="json") == {
        "vendor": {
            "type": "object",
            "count": 3,
            "keys": ["builds", "password", "users"],
        }
    }


def test_raw_json_pointer_projection_is_exact_and_redacted() -> None:
    result = shape_raw(
        {
            "user": {"account": "tester", "passwordHash": "hash"},
            "builds": {"296": "版本一"},
        },
        view="summary",
        pointers=("/user/account", "/user/passwordHash", "/builds/296"),
    )

    assert result.model_dump(mode="json") == {
        "vendor": {
            "/user/account": "tester",
            "/user/passwordHash": "<redacted>",
            "/builds/296": "版本一",
        }
    }


def test_raw_full_rejects_large_stdout_payload_with_recovery_details() -> None:
    with pytest.raises(CommandError) as raised:
        shape_raw({"items": ["中文"] * 100}, view="full", max_bytes=40)

    assert raised.value.code == "OUTPUT_TOO_LARGE"
    assert raised.value.details["bytes"] > 40
    assert raised.value.details["max_bytes"] == 40
    assert raised.value.details["keys"] == ["items"]
