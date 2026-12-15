"""U7/O-3: a TaskGroup-wrapped failure must not surface as INTERNAL_ERROR."""

from __future__ import annotations

from zentao_cli.domain import ApiError
from zentao_cli.presentation.errors import map_error


def test_group_with_api_error_maps_the_api_error() -> None:
    group = ExceptionGroup("task group", [ApiError("您访问的对象并不存在！")])

    mapped = map_error(group)

    assert mapped.code == "API_ERROR"
    assert "并不存在" in mapped.message
    assert mapped.exit_code == 4


def test_group_with_plain_exception_keeps_internal_error_and_leaf_type() -> None:
    group = ExceptionGroup("task group", [ValueError("boom")])

    mapped = map_error(group)

    assert mapped.code == "INTERNAL_ERROR"
    assert mapped.details["type"] == "ValueError"


def test_nested_group_maps_the_first_leaf() -> None:
    group = ExceptionGroup(
        "outer",
        [ExceptionGroup("inner", [ApiError("inner failure"), ValueError("second")])],
    )

    mapped = map_error(group)

    assert mapped.code == "API_ERROR"
    assert mapped.message == "inner failure"


def test_leaf_command_error_is_returned_unchanged() -> None:
    from zentao_cli.domain import CommandError

    original = CommandError("WRITE_OUTCOME_UNKNOWN", "不得自动重发")

    assert map_error(ExceptionGroup("g", [original])) is original
