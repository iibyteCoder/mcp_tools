"""W1: one definition each for agent-facing error codes and process exit codes.

The frozen tables below were exported from the pre-refactor tree
(`CommandError` code arguments + `map_error` behaviour). They must keep matching
byte for byte, so a rename or a value change anywhere fails here first.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import click
import httpx
import pytest
from filelock import Timeout
from pydantic import ValidationError

from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    CommandError,
    ConfigurationError,
    ExportError,
    SessionExpiredError,
    ZentaoError,
)
from zentao_cli.domain.errors import ErrorCode, ExitCode
from zentao_cli.modules.bugs.enums import BugAssignmentError, BugCreateError, BugFormError
from zentao_cli.modules.efforts.enums import EffortError
from zentao_cli.modules.tasks.enums import TaskError
from zentao_cli.platform.operations.models import OperationError
from zentao_cli.presentation.errors import map_error
from zentao_cli.workflows.daily.models import DailyError

SRC = Path(__file__).resolve().parents[1] / "src"

ERROR_CODE_VALUES = (
    "API_ERROR",
    "AUTHENTICATION_ERROR",
    "BUILD_AMBIGUOUS",
    "BUILD_NOT_ALLOWED",
    "BUILD_REQUIRED",
    "BUILD_SCOPE_REQUIRED",
    "CAPABILITY_UNAVAILABLE",
    "CONFIGURATION_ERROR",
    "CONFIRMATION_MISMATCH",
    "DUPLICATE_BUG_REQUIRED",
    "EXPORT_ERROR",
    "IDENTITY_UNVERIFIED",
    "INPUT_CHANGED",
    "INTERNAL_ERROR",
    "INVALID_COMMENT",
    "INVALID_COMMENT_TARGET",
    "INVALID_EVIDENCE",
    "INVALID_INPUT",
    "INVALID_OPERATION_RECORD",
    "INVALID_PLAN",
    "INVALID_UPLOAD",
    "JSON_POINTER_NOT_FOUND",
    "NETWORK_ERROR",
    "NETWORK_TIMEOUT",
    "OPERATION_BUSY",
    "OPERATION_NOT_FOUND",
    "OPERATION_NOT_SUBMITTED",
    "OPERATION_SCOPE_MISMATCH",
    "OUTPUT_TOO_LARGE",
    "PERMISSION_DENIED",
    "PLAN_STALE",
    "PRECONDITION_FAILED",
    "SESSION_EXPIRED",
    "STATUS_CONFLICT",
    "TARGET_MISMATCH",
    "UNSUPPORTED_RECORD",
    "USAGE_ERROR",
    "WRITE_FIELD_NOT_ALLOWED",
    "WRITE_OUTCOME_UNKNOWN",
    "WRITE_PARTIALLY_APPLIED",
    "WRITE_VERIFICATION_FAILED",
    "ZENTAO_ERROR",
)

# Every code value a `CommandError` is raised with anywhere under src/.
EMITTED_CODE_VALUES = (
    "API_ERROR",
    "ASSIGNEE_NOT_AVAILABLE",
    "AUTHENTICATION_ERROR",
    "BUILD_AMBIGUOUS",
    "BUILD_NOT_ALLOWED",
    "BUILD_REQUIRED",
    "BUILD_SCOPE_REQUIRED",
    "CAPABILITY_UNAVAILABLE",
    "COMMENT_REQUIRED",
    "CONFIGURATION_ERROR",
    "CONFIRMATION_MISMATCH",
    "DUPLICATE_BUG_REQUIRED",
    "DUPLICATE_RECORD",
    "EMPTY_EDIT",
    "EXPORT_ERROR",
    "FIELD_NOT_ALLOWED",
    "IDENTITY_REQUIRED",
    "IDENTITY_UNVERIFIED",
    "INPUT_CHANGED",
    "INTERNAL_ERROR",
    "INVALID_ASSIGNMENT_TARGET",
    "INVALID_BUG_DRAFT",
    "INVALID_COMMENT",
    "INVALID_COMMENT_TARGET",
    "INVALID_EVIDENCE",
    "INVALID_FORMAT",
    "INVALID_FORM_SCOPE",
    "INVALID_INPUT",
    "INVALID_OPERATION_RECORD",
    "INVALID_PLAN",
    "INVALID_QUERY",
    "INVALID_UPLOAD",
    "JSON_POINTER_NOT_FOUND",
    "LEVEL_NOT_AVAILABLE",
    "MODULE_NOT_IN_TREE",
    "NETWORK_ERROR",
    "NETWORK_TIMEOUT",
    "NOT_OWN_EFFORT",
    "OPERATION_BUSY",
    "OPERATION_NOT_FOUND",
    "OPERATION_NOT_SUBMITTED",
    "OPERATION_SCOPE_MISMATCH",
    "OUTPUT_EXISTS",
    "OUTPUT_TOO_LARGE",
    "PAGINATION_STALLED",
    "PERMISSION_DENIED",
    "PLAN_STALE",
    "PRECONDITION_FAILED",
    "READ_LIMIT_EXCEEDED",
    "SCOPE_REQUIRED",
    "SESSION_EXPIRED",
    "STATUS_CONFLICT",
    "TARGET_MISMATCH",
    "TASK_PROJECT_MISMATCH",
    "TASK_WRITE_UNSUPPORTED",
    "TYPE_NOT_AVAILABLE",
    "UNSUPPORTED_OPERATION",
    "UNSUPPORTED_RECORD",
    "UNSUPPORTED_TASK",
    "USAGE_ERROR",
    "VERSION_NOT_AVAILABLE",
    "WRITE_FIELD_NOT_ALLOWED",
    "WRITE_OUTCOME_UNKNOWN",
    "WRITE_PARTIALLY_APPLIED",
    "ZENTAO_ERROR",
)

MODULE_ERROR_ENUM_VALUES = {
    "TaskError": {
        "SCOPE_REQUIRED": "SCOPE_REQUIRED",
        "EMPTY_EDIT": "EMPTY_EDIT",
        "UNSUPPORTED_TASK": "UNSUPPORTED_TASK",
        "UNSUPPORTED_OPERATION": "UNSUPPORTED_OPERATION",
        "IDENTITY_REQUIRED": "IDENTITY_REQUIRED",
        "INVALID_QUERY": "INVALID_QUERY",
        "PROJECT_MISMATCH": "TASK_PROJECT_MISMATCH",
        "PAGINATION_STALLED": "PAGINATION_STALLED",
        "READ_LIMIT_EXCEEDED": "READ_LIMIT_EXCEEDED",
        "TASK_WRITE_UNSUPPORTED": "TASK_WRITE_UNSUPPORTED",
        "FIELD_NOT_ALLOWED": "FIELD_NOT_ALLOWED",
        "COMMENT_REQUIRED": "COMMENT_REQUIRED",
    },
    "EffortError": {
        "READ_LIMIT_EXCEEDED": "READ_LIMIT_EXCEEDED",
        "TARGET_MISMATCH": "TARGET_MISMATCH",
        "DUPLICATE_RECORD": "DUPLICATE_RECORD",
        "NOT_OWN_EFFORT": "NOT_OWN_EFFORT",
    },
    "DailyError": {
        "READ_LIMIT_EXCEEDED": "READ_LIMIT_EXCEEDED",
        "READ_TRUNCATED": "READ_TRUNCATED",
        "READ_FAILED": "READ_FAILED",
        "INVALID_FORMAT": "INVALID_FORMAT",
        "OUTPUT_EXISTS": "OUTPUT_EXISTS",
    },
    "BugAssignmentError": {"INVALID_TARGET": "INVALID_ASSIGNMENT_TARGET"},
    "BugCreateError": {
        "INVALID_DRAFT": "INVALID_BUG_DRAFT",
        "MODULE_NOT_IN_TREE": "MODULE_NOT_IN_TREE",
        "TYPE_NOT_AVAILABLE": "TYPE_NOT_AVAILABLE",
        "VERSION_NOT_AVAILABLE": "VERSION_NOT_AVAILABLE",
        "LEVEL_NOT_AVAILABLE": "LEVEL_NOT_AVAILABLE",
        "ASSIGNEE_NOT_AVAILABLE": "ASSIGNEE_NOT_AVAILABLE",
        "RESPONSE_INVALID": "CREATE_RESPONSE_INVALID",
    },
    "BugFormError": {
        "INVALID_SCOPE": "INVALID_FORM_SCOPE",
        "OPTIONS_UNAVAILABLE": "FORM_OPTIONS_UNAVAILABLE",
        "ASSIGNEES_UNAVAILABLE": "ASSIGNEES_UNAVAILABLE",
    },
}

MODULE_ERROR_ENUMS = {
    "TaskError": TaskError,
    "EffortError": EffortError,
    "DailyError": DailyError,
    "BugAssignmentError": BugAssignmentError,
    "BugCreateError": BugCreateError,
    "BugFormError": BugFormError,
}

# Codes that used to be bare string literals at their raise sites.
CENTRALIZED_CODES = (
    "BUILD_AMBIGUOUS",
    "BUILD_NOT_ALLOWED",
    "BUILD_REQUIRED",
    "BUILD_SCOPE_REQUIRED",
    "DUPLICATE_BUG_REQUIRED",
    "INVALID_COMMENT",
    "INVALID_COMMENT_TARGET",
    "INVALID_EVIDENCE",
    "INVALID_UPLOAD",
    "JSON_POINTER_NOT_FOUND",
    "OUTPUT_TOO_LARGE",
    "USAGE_ERROR",
    "WRITE_FIELD_NOT_ALLOWED",
)

OPERATION_ERROR_MEMBER_NAMES = (
    "NOT_FOUND",
    "NOT_SUBMITTED",
    "SCOPE_MISMATCH",
    "INPUT_CHANGED",
    "INVALID_PLAN",
    "INVALID_RECORD",
    "CAPABILITY_UNAVAILABLE",
    "OUTCOME_UNKNOWN",
    "VERIFICATION_FAILED",
    "PRECONDITION_FAILED",
    "IDENTITY_UNVERIFIED",
    "TARGET_MISMATCH",
    "PERMISSION_DENIED",
    "CONFIRMATION_MISMATCH",
    "PLAN_STALE",
    "STATUS_CONFLICT",
    "WRITE_PARTIALLY_APPLIED",
    "UNSUPPORTED_RECORD",
)

EXIT_CODES = {"GENERAL": 1, "CONFIGURATION": 2, "AUTHENTICATION": 3, "API": 4, "EXPORT": 5}


@dataclass(frozen=True)
class MapErrorCase:
    label: str
    factory: Callable[[], Exception]
    code: str
    exit_code: int
    retryable: bool = False
    details_keys: tuple[str, ...] = ()
    same_object: bool = False


def _validation_error() -> Exception:
    return ValidationError.from_exception_data(
        "model", [{"type": "missing", "loc": ("field",), "input": {}}]
    )


MAP_ERROR_CASES = (
    MapErrorCase(
        "CommandError",
        lambda: CommandError("SOME_CODE", "boom", retryable=True, exit_code=4),
        "SOME_CODE",
        4,
        retryable=True,
        same_object=True,
    ),
    MapErrorCase("filelock.Timeout", lambda: Timeout("lock"), "OPERATION_BUSY", 1),
    MapErrorCase("pydantic.ValidationError", _validation_error, "INVALID_INPUT", 2),
    MapErrorCase("click.UsageError", lambda: click.UsageError("bad usage"), "INVALID_INPUT", 2),
    MapErrorCase("UnicodeError", lambda: UnicodeError("bad bytes"), "INVALID_INPUT", 2),
    MapErrorCase(
        "ConfigurationError", lambda: ConfigurationError("bad config"), "CONFIGURATION_ERROR", 2
    ),
    MapErrorCase(
        "SessionExpiredError",
        lambda: SessionExpiredError("expired"),
        "SESSION_EXPIRED",
        3,
        details_keys=("recovery",),
    ),
    MapErrorCase(
        "AuthenticationError",
        lambda: AuthenticationError("auth failed"),
        "AUTHENTICATION_ERROR",
        3,
    ),
    MapErrorCase("ApiError", lambda: ApiError("api failed"), "API_ERROR", 4),
    MapErrorCase("ExportError", lambda: ExportError("export failed"), "EXPORT_ERROR", 5),
    MapErrorCase(
        "httpx.InvalidURL",
        lambda: httpx.InvalidURL("Invalid port: ':1'"),
        "CONFIGURATION_ERROR",
        2,
    ),
    MapErrorCase(
        "httpx.TimeoutException",
        lambda: httpx.ConnectTimeout("timeout"),
        "NETWORK_TIMEOUT",
        4,
        retryable=True,
    ),
    MapErrorCase(
        "httpx.ConnectError",
        lambda: httpx.ConnectError("connect failed"),
        "NETWORK_ERROR",
        4,
        retryable=True,
    ),
    MapErrorCase("ZentaoError", lambda: ZentaoError("generic zentao"), "ZENTAO_ERROR", 1),
    MapErrorCase(
        "ExceptionGroup[ValueError]",
        lambda: ExceptionGroup("g", [ValueError("x")]),
        "INTERNAL_ERROR",
        1,
        details_keys=("type",),
    ),
    MapErrorCase(
        "ExceptionGroup[ApiError]",
        lambda: ExceptionGroup("g", [ApiError("api failed")]),
        "API_ERROR",
        4,
    ),
    MapErrorCase(
        "ValueError",
        lambda: ValueError("plain"),
        "INTERNAL_ERROR",
        1,
        details_keys=("type",),
    ),
    MapErrorCase(
        "ExceptionGroup[ExceptionGroup[ApiError]]",
        lambda: ExceptionGroup("outer", [ExceptionGroup("inner", [ApiError("api failed")])]),
        "API_ERROR",
        4,
    ),
    MapErrorCase(
        "ExceptionGroup[CommandError]",
        lambda: ExceptionGroup("g", [CommandError("SOME_CODE", "leaf")]),
        "SOME_CODE",
        1,
    ),
    MapErrorCase(
        "BaseExceptionGroup[KeyboardInterrupt]",
        lambda: BaseExceptionGroup("g", [KeyboardInterrupt()]),
        "INTERNAL_ERROR",
        1,
        details_keys=("type",),
    ),
)


def _sources() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def _command_error_code_arguments() -> list[tuple[str, int, ast.expr]]:
    calls: list[tuple[str, int, ast.expr]] = []
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = func.id if isinstance(func, ast.Name) else ""
            if name == "CommandError" and node.args:
                calls.append((path.relative_to(SRC).as_posix(), node.lineno, node.args[0]))
    return calls


def _resolve_argument(argument: ast.expr) -> set[str]:
    if isinstance(argument, ast.Constant) and isinstance(argument.value, str):
        return {argument.value}
    if isinstance(argument, ast.Attribute) and isinstance(argument.value, ast.Name):
        enum = MODULE_ERROR_ENUMS.get(argument.value.id, ErrorCode)
        member = enum[argument.attr]
        return {str(member.value)}
    if isinstance(argument, ast.IfExp):
        return _resolve_argument(argument.body) | _resolve_argument(argument.orelse)
    return set()


def test_error_code_values_are_frozen() -> None:
    assert tuple(sorted(member.value for member in ErrorCode)) == ERROR_CODE_VALUES
    assert len(set(ERROR_CODE_VALUES)) == len(ERROR_CODE_VALUES)


def test_every_emitted_code_has_a_single_declared_owner() -> None:
    arguments = _command_error_code_arguments()
    assert len(arguments) > 100

    emitted: set[str] = set()
    for _source, _line, argument in arguments:
        emitted |= _resolve_argument(argument)
    assert tuple(sorted(emitted)) == EMITTED_CODE_VALUES

    declared = set(ERROR_CODE_VALUES)
    for members in MODULE_ERROR_ENUM_VALUES.values():
        declared |= set(members.values())
    assert emitted <= declared


def test_source_never_passes_a_literal_code_to_command_error() -> None:
    literals = [
        f"{source}:{line}"
        for source, line, argument in _command_error_code_arguments()
        if isinstance(argument, ast.Constant)
    ]
    assert literals == []

    needle = 'CommandError("'
    raw_hits = [
        f"{path.relative_to(SRC).as_posix()}:{lineno}"
        for path in _sources()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if needle in line
    ]
    assert raw_hits == []


def test_every_code_argument_is_an_enum_reference() -> None:
    unexpected: list[str] = []
    for source, line, argument in _command_error_code_arguments():
        if isinstance(argument, ast.Attribute):
            continue
        if isinstance(argument, ast.IfExp):
            assert isinstance(argument.body, ast.Attribute)
            assert isinstance(argument.orelse, ast.Attribute)
            continue
        if isinstance(argument, ast.Name) and argument.id == "code":
            continue
        unexpected.append(f"{source}:{line}: {ast.unparse(argument)}")
    assert unexpected == []


def test_centralized_codes_are_defined_exactly_once() -> None:
    for code in CENTRALIZED_CODES:
        needle = f'"{code}"'
        hits = [
            f"{path.relative_to(SRC).as_posix()}:{lineno}"
            for path in _sources()
            for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if needle in line
        ]
        assert len(hits) == 1, (code, hits)
        assert hits[0].startswith("zentao_cli/domain/errors.py:"), (code, hits)


def test_module_private_error_enums_are_unchanged() -> None:
    for name, enum in MODULE_ERROR_ENUMS.items():
        members = {member.name: member.value for member in enum}
        assert members == MODULE_ERROR_ENUM_VALUES[name], name


def test_operation_error_is_a_compatibility_alias_of_error_code() -> None:
    assert OperationError is ErrorCode
    assert len(OPERATION_ERROR_MEMBER_NAMES) == 18
    for name in OPERATION_ERROR_MEMBER_NAMES:
        assert OperationError[name] is ErrorCode[name]


def test_exit_code_values_are_frozen() -> None:
    assert {member.name: int(member) for member in ExitCode} == EXIT_CODES


def test_error_classes_use_exit_code_members() -> None:
    assert ZentaoError.exit_code == ExitCode.GENERAL
    assert ConfigurationError.exit_code == ExitCode.CONFIGURATION
    assert AuthenticationError.exit_code == ExitCode.AUTHENTICATION
    assert SessionExpiredError.exit_code == ExitCode.AUTHENTICATION
    assert ApiError.exit_code == ExitCode.API
    assert ExportError.exit_code == ExitCode.EXPORT
    assert CommandError("X", "y").exit_code == ExitCode.GENERAL


def test_no_bare_numeric_exit_code_in_source() -> None:
    bare: list[str] = []
    for path in _sources():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for keyword in node.keywords:
                value = keyword.value
                if (
                    keyword.arg == "exit_code"
                    and isinstance(value, ast.Constant)
                    and isinstance(value.value, int)
                ):
                    bare.append(f"{path.relative_to(SRC).as_posix()}:{node.lineno}")
    assert bare == []

    presentation = (SRC / "zentao_cli" / "presentation" / "errors.py").read_text(encoding="utf-8")
    for number in ("1", "2", "3", "4", "5"):
        assert f"exit_code={number}" not in presentation


def test_payload_keeps_plain_string_codes() -> None:
    error = CommandError(ErrorCode.PLAN_STALE, "x")
    payload = json.loads(json.dumps(error.payload().model_dump(mode="json")))
    assert payload["code"] == "PLAN_STALE"


@pytest.mark.parametrize("case", MAP_ERROR_CASES, ids=[case.label for case in MAP_ERROR_CASES])
def test_map_error_contract_is_frozen(case: MapErrorCase) -> None:
    error = case.factory()
    mapped = map_error(error)

    assert mapped.code == case.code
    assert int(mapped.exit_code) == case.exit_code
    assert mapped.retryable is case.retryable
    assert tuple(sorted(mapped.details)) == case.details_keys
    assert (mapped is error) is case.same_object
