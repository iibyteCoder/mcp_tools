"""W4: one plan-output implementation, ordered prechecks, one readable plan view."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import click
import pytest
from click.testing import CliRunner

from zentao_cli import composition
from zentao_cli.domain import CommandError, CommandResult, ConfigurationError, Profile
from zentao_cli.modules.bugs.rendering import render_create
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.presentation import access_commands, execution
from zentao_cli.presentation.cli import cli
from zentao_cli.presentation.context import AppContext
from zentao_cli.presentation.plan_output import (
    PLAN_OUTPUT_EXISTS,
    ensure_output_available,
    plan_response,
    write_plan,
)

PLAN: dict[str, Any] = {
    "schema_version": "zentao-cli.bug-create-plan/v1",
    "operation": "bug.create",
    "operation_id": "11111111-1111-4111-8111-111111111111",
    "actor": "tester",
    "payload": {
        "product": 62,
        "project": "369",
        "module": 0,
        "branch": "trunk",
        "type": "codeerror",
        "severity": "3",
        "pri": "3",
        "assignedTo": "chenw",
        "title": "[W4] 计划输出验证",
    },
    "precondition": {
        "before_max_bug_id": 0,
        "existing_bugs": [],
        "opened_build_source": "form-options",
        "assignee_evidence": "form",
    },
}
APPLIED: dict[str, Any] = {"outcome": "created", "bug_id": 9001}

# One write command per --plan-out implementation; the family owns the response
# shape: Bug commands wrap the plan, task/effort commands answer with the plan.
WRITE_COMMANDS: tuple[tuple[str, list[str], str], ...] = (
    ("qa.bug.assign", ["qa", "bug", "assign", "7", "--assignee", "tester"], "wrapper"),
    (
        "qa.bug.create",
        ["qa", "bug", "create", "--product-id", "62", "--title", "W4 标题", "--steps", "步骤"],
        "wrapper",
    ),
    ("qa.bug.comment", ["qa", "bug", "comment", "7", "--body", "备注"], "wrapper"),
    ("qa.bug.resolve", ["qa", "bug", "resolve", "7", "--resolution", "fixed"], "wrapper"),
    ("project.task.edit", ["project", "task", "edit", "7", "--name", "新名称"], "bare"),
    ("project.task.finish", ["project", "task", "finish", "7", "--comment", "完成"], "bare"),
    (
        "work.effort.add",
        [
            "work",
            "effort",
            "add",
            "--task-id",
            "7",
            "--date",
            "2026-09-04",
            "--hours",
            "0.25",
            "--remaining",
            "3.75",
            "--content",
            "工作内容",
        ],
        "bare",
    ),
    (
        "work.effort.edit",
        [
            "work",
            "effort",
            "edit",
            "12",
            "--task-id",
            "7",
            "--date",
            "2026-09-04",
            "--hours",
            "0.25",
            "--remaining",
            "3.75",
            "--content",
            "工作内容",
        ],
        "bare",
    ),
)
COMMAND_IDS = [item[0] for item in WRITE_COMMANDS]


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate profile config and the real local journal from the test process."""
    monkeypatch.setenv("ZENTAO_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setattr(
        composition, "user_data_dir", lambda *_args, **_kwargs: tmp_path / "user-data"
    )
    return tmp_path


def _planner(freeze: Any, operation: str) -> Any:
    async def plan(*args: object, **kwargs: object) -> dict[str, Any]:
        del args, kwargs
        return await freeze(operation)

    return plan


def _runtime(journal_root: Path, calls: list[str], *, fail: bool = False) -> type:
    """Runtime whose plan services journal a real record, then answer or fail."""
    store = OperationStore(journal_root, "w4-scope")

    async def freeze(operation: str) -> dict[str, Any]:
        calls.append(operation)
        store.create(str(uuid4()), operation, {"operation": operation})
        if fail:
            raise CommandError("TEST_PLAN_FAILED", "计划阶段失败")
        return dict(PLAN)

    async def apply(plan: dict[str, Any]) -> dict[str, Any]:
        del plan
        return dict(APPLIED)

    class Runtime:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs

        async def __aenter__(self) -> SimpleNamespace:
            return SimpleNamespace(
                backend_name="legacy",
                bug_ops=SimpleNamespace(
                    assignment=SimpleNamespace(plan=_planner(freeze, "bug.assign")),
                    creation=SimpleNamespace(plan_document=_planner(freeze, "bug.create")),
                    comment=SimpleNamespace(plan_document=_planner(freeze, "bug.comment")),
                    resolution=SimpleNamespace(plan=_planner(freeze, "bug.resolve")),
                ),
                task_writes=SimpleNamespace(plan=_planner(freeze, "task.write")),
                efforts=SimpleNamespace(plan_effort=_planner(freeze, "effort.add")),
                effort_edits=SimpleNamespace(plan_effort=_planner(freeze, "effort.edit")),
                ops=SimpleNamespace(apply=apply),
            )

        async def __aexit__(self, *args: object) -> None:
            del args

    return Runtime


# --- plan_output: one place for the precheck, the write and the bug shape ---


def test_ensure_output_available_rejects_an_existing_destination(tmp_path: Path) -> None:
    target = tmp_path / "plan.json"
    target.write_text("{}", encoding="utf-8")

    with pytest.raises(click.UsageError) as raised:
        ensure_output_available(target)

    assert str(raised.value) == PLAN_OUTPUT_EXISTS
    ensure_output_available(None)


def test_write_plan_returns_the_written_path_and_never_overwrites(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "plan.json"

    assert write_plan(None, PLAN) is None
    written = write_plan(target, PLAN)

    assert written == str(target.resolve())
    assert json.loads(target.read_text(encoding="utf-8")) == PLAN
    with pytest.raises(ConfigurationError) as raised:
        write_plan(target, PLAN)
    assert "已存在" in str(raised.value)


def test_plan_response_keeps_the_bug_write_shape() -> None:
    assert plan_response(PLAN, None) == {"plan": PLAN, "output": None}
    assert plan_response(PLAN, "plan.json") == {"plan": PLAN, "output": "plan.json"}


# --- ordering: an existing --plan-out fails before any plan and journal record ---


@pytest.mark.parametrize(("command", "tokens", "shape"), WRITE_COMMANDS, ids=COMMAND_IDS)
def test_existing_plan_out_fails_before_plan_and_journal(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    tokens: list[str],
    shape: str,
) -> None:
    del shape
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime(journal_root, calls))
    target = workspace / "existing-plan.json"
    target.write_text("{}", encoding="utf-8")

    result = CliRunner().invoke(cli, ["--json", *tokens, "--plan-out", str(target)])

    assert result.exit_code == 2, result.output
    payload = json.loads(result.output)
    assert payload["error"]["code"] == "USAGE_ERROR"
    assert payload["error"]["message"] == PLAN_OUTPUT_EXISTS
    assert calls == []
    assert list(journal_root.rglob("*.json")) == []
    assert target.read_text(encoding="utf-8") == "{}"


# --- response shapes stay exactly what they were before the batch ---


@pytest.mark.parametrize(("command", "tokens", "shape"), WRITE_COMMANDS, ids=COMMAND_IDS)
def test_plan_mode_response_shape_is_unchanged(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    tokens: list[str],
    shape: str,
) -> None:
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime(journal_root, calls))

    result = CliRunner().invoke(cli, ["--json", *tokens])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is True
    assert payload["command"] == command
    assert payload["meta"] == {"profile": "default", "backend": "legacy"}
    if shape == "wrapper":
        assert payload["data"] == {"plan": PLAN, "output": None}
    else:
        assert payload["data"] == PLAN
    assert calls


@pytest.mark.parametrize(("command", "tokens", "shape"), WRITE_COMMANDS, ids=COMMAND_IDS)
def test_plan_out_is_written_atomically_and_reported(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    tokens: list[str],
    shape: str,
) -> None:
    del command
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime(journal_root, calls))
    target = workspace / "plans" / "plan.json"

    result = CliRunner().invoke(cli, ["--json", *tokens, "--plan-out", str(target)])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert json.loads(target.read_text(encoding="utf-8")) == PLAN
    if shape == "wrapper":
        assert payload["data"] == {"plan": PLAN, "output": str(target.resolve())}
    else:
        assert payload["data"] == PLAN


@pytest.mark.parametrize(("command", "tokens", "shape"), WRITE_COMMANDS, ids=COMMAND_IDS)
def test_execute_mode_still_returns_the_apply_result(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    tokens: list[str],
    shape: str,
) -> None:
    del command, shape
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime(journal_root, calls))

    result = CliRunner().invoke(cli, ["--json", *tokens, "--execute"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["data"] == APPLIED
    assert calls


@pytest.mark.parametrize(("command", "tokens", "shape"), WRITE_COMMANDS, ids=COMMAND_IDS)
def test_failure_envelope_shape_is_unchanged(
    workspace: Path,
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    tokens: list[str],
    shape: str,
) -> None:
    del shape
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(
        execution, "ApplicationRuntime", _runtime(journal_root, calls, fail=True)
    )

    result = CliRunner().invoke(cli, ["--json", *tokens])

    assert result.exit_code == 1, result.output
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["command"] == command
    assert payload["error"]["code"] == "TEST_PLAN_FAILED"
    assert payload["meta"] == {"profile": "default", "backend": "legacy"}
    assert calls


# --- one execution tail for every command adapter ---


def _context() -> AppContext:
    return AppContext(profile=Profile(name="default"), json_mode=True, concurrency=1)


def _capture(monkeypatch: pytest.MonkeyPatch) -> list[CommandResult]:
    emitted: list[CommandResult] = []

    def record(result: CommandResult, *, json_mode: bool) -> None:
        assert json_mode is True
        emitted.append(result)

    monkeypatch.setattr(execution, "emit_result", record)
    return emitted


def _runtime_with_backend(backend_name: str) -> type:
    class Runtime:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs

        async def __aenter__(self) -> SimpleNamespace:
            return SimpleNamespace(backend_name=backend_name)

        async def __aexit__(self, *args: object) -> None:
            del args

    return Runtime


def test_every_adapter_shares_the_one_execution_tail() -> None:
    for adapter in (execution.execute, execution.execute_local, execution.execute_async):
        assert "_run_and_emit" in adapter.__code__.co_names
    assert callable(execution._run_and_emit)
    assert access_commands.execute_async is execution.execute_async
    assert not hasattr(access_commands, "_execute_direct")
    assert not hasattr(access_commands, "_success")
    assert not hasattr(access_commands, "emit_result")


def test_meta_backend_exists_only_where_a_runtime_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted = _capture(monkeypatch)
    context = _context()

    async def doctor() -> dict[str, Any]:
        return {"authenticated": True}

    async def show(application: object) -> dict[str, Any]:
        del application
        return {"bugs": []}

    execution.execute_local(context, "system.profile.show", lambda: {"profiles": []})
    execution.execute_async(context, "system.doctor", doctor)
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime_with_backend("legacy"))
    execution.execute(context, "qa.bug.show", show)

    assert [item.meta.backend for item in emitted] == [None, None, "legacy"]
    assert [item.meta.profile for item in emitted] == ["default"] * 3
    assert all(item.ok for item in emitted)


def test_execution_tail_keeps_backend_when_mapping_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    emitted = _capture(monkeypatch)
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime_with_backend("legacy"))

    async def fail(application: object) -> dict[str, Any]:
        del application
        raise CommandError("TEST_PLAN_FAILED", "计划阶段失败")

    with pytest.raises(click.exceptions.Exit) as raised:
        execution.execute(_context(), "qa.bug.create", fail)

    assert raised.value.exit_code == 1
    failure = emitted[-1]
    assert failure.ok is False
    assert failure.error is not None
    assert failure.error.code == "TEST_PLAN_FAILED"
    assert failure.meta.backend == "legacy"


# --- the create plan renderer understands both the wrapper and a bare plan ---


def test_render_create_reads_the_wrapped_plan(capsys: pytest.CaptureFixture[str]) -> None:
    render_create(plan_response(PLAN, "plans/plan.json"))

    rendered = capsys.readouterr().out
    assert f"Plan: {PLAN['operation_id']}" in rendered
    assert "[W4] 计划输出验证" in rendered
    assert "Plan file: plans/plan.json" in rendered
    assert "{" not in rendered


def test_render_create_also_accepts_an_unwrapped_plan(
    capsys: pytest.CaptureFixture[str],
) -> None:
    render_create(dict(PLAN))

    rendered = capsys.readouterr().out
    assert f"Plan: {PLAN['operation_id']}" in rendered
    assert "{" not in rendered


def test_render_create_keeps_the_outcome_branch(capsys: pytest.CaptureFixture[str]) -> None:
    render_create({"outcome": "created", "bug_id": 9001, "adopted": False})

    rendered = capsys.readouterr().out
    assert "Outcome: created bug_id=9001 adopted=False" in rendered


class _TtyStdout:
    """Minimal stdout that claims to be a terminal so human rendering is used."""

    def __init__(self) -> None:
        self.chunks: list[str] = []

    def isatty(self) -> bool:
        return True

    def write(self, text: str) -> int:
        self.chunks.append(text)
        return len(text)

    def flush(self) -> None:
        return None


def test_qabug_create_plan_mode_prints_a_plan_not_a_python_dict(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal_root = workspace / "journal"
    calls: list[str] = []
    monkeypatch.setattr(execution, "ApplicationRuntime", _runtime(journal_root, calls))
    echoed: list[str] = []
    monkeypatch.setattr(click, "echo", lambda message="", **kwargs: echoed.append(str(message)))
    monkeypatch.setattr(sys, "stdout", _TtyStdout())

    cli.main(
        args=[
            "qa",
            "bug",
            "create",
            "--product-id",
            "62",
            "--title",
            "W4 标题",
            "--steps",
            "步骤",
        ],
        standalone_mode=False,
    )

    rendered = "\n".join(echoed)
    assert f"Plan: {PLAN['operation_id']}" in rendered
    assert "Title: [W4] 计划输出验证" in rendered
    assert "{" not in rendered
    assert calls
