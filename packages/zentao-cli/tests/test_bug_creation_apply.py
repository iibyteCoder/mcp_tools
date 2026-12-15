"""U3 apply layer: write once, three-state verification, adoption, no resend."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner

from zentao_cli.domain import CommandError, IdentitySummary
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.models import BugSummary
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import OperationError
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.presentation.cli import cli

PRODUCT_ID = 62
PROJECT_ID = 369
TITLE = "[U3] 创建链路验证"
STEPS = "[步骤]\n1. 打开提 Bug 页面\n[期望]\n可提交"
PAGE_BUILDS = ("trunk", "296", "293", "290", "259")
ACCOUNT = "operator"
CREATED_ID = 9001


def form_options() -> BugFormOptions:
    return BugFormOptions(
        modules=(BugModuleOption(id=0, name="/"),),
        types=(FormOption(value="codeerror", label="代码错误"),),
        versions=(FormOption(value="trunk", label="主干"),),
        severities=tuple(FormOption(value=str(level), label=str(level)) for level in (1, 2, 3, 4)),
        priorities=tuple(FormOption(value=str(level), label=str(level)) for level in (1, 2, 3, 4)),
    )


def draft(**overrides: object) -> BugCreateDraft:
    values: dict[str, object] = {
        "product_id": PRODUCT_ID,
        "project_id": PROJECT_ID,
        "title": TITLE,
        "steps": STEPS,
    }
    values.update(overrides)
    return BugCreateDraft.model_validate(values)


def created_detail(bug_id: int = CREATED_ID, *, title: str = TITLE) -> object:
    return build_bug_detail(
        {
            "bug": {
                "id": bug_id,
                "title": title,
                "status": "active",
                "product": PRODUCT_ID,
                "project": PROJECT_ID,
                "module": 0,
                "severity": 3,
                "pri": 3,
                "type": "codeerror",
                "openedBuild": "trunk",
                "assignedTo": "chenw",
                "openedBy": ACCOUNT,
            },
            "users": {"chenw": "陈薇"},
            "actions": {
                "1": {"id": 11, "actor": ACCOUNT, "action": "opened", "comment": ""},
            },
        }
    )


class Gateway:
    backend_name = "legacy"

    def __init__(
        self,
        *,
        recent: tuple[BugSummary, ...] = (),
        timeout: bool = False,
        adopt: tuple[BugSummary, ...] = (),
    ) -> None:
        self.recent = list(recent)
        self.timeout = timeout
        self.adopt = adopt
        self.writes = 0
        self.payloads: list[dict[str, object]] = []
        self.reads: list[int] = []

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account=ACCOUNT, display_name="Operator")

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        return form_options()

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        return (PersonReference(account="chenw", name="陈薇"),)

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        return PAGE_BUILDS

    async def bugs(self, query: object = None) -> tuple[BugSummary, ...]:
        return tuple(self.recent)

    async def bug(self, bug_id: int):
        self.reads.append(bug_id)
        return created_detail(bug_id)

    async def create_bug(self, payload: dict[str, object]) -> dict[str, object]:
        self.writes += 1
        self.payloads.append(payload)
        self.recent = [*self.adopt, *self.recent]
        if self.timeout:
            raise httpx.ReadTimeout("create response timed out")
        return {
            "status": "success",
            "result": "success",
            "locate": f"/zentao/bug-view-{CREATED_ID}.html",
        }


def service(tmp_path, gateway: Gateway) -> BugCreateService:
    return BugCreateService(gateway, OperationStore(tmp_path, ACCOUNT))


@pytest.mark.asyncio
async def test_apply_writes_once_and_verifies_created_bug(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft(opened_build=("296",)))

    result = await flow.apply(plan)

    assert gateway.writes == 1
    assert result["outcome"] == "created"
    assert result["bug_id"] == CREATED_ID
    assert result["adopted"] is False
    assert result["opened_action_id"] == 11
    assert "title" in result["matched"]
    assert gateway.payloads[0]["status"] == "active"
    assert gateway.payloads[0]["openedBuild"] == ["296"]


@pytest.mark.asyncio
async def test_repeated_apply_never_writes_again(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft())

    first = await flow.apply(plan)
    second = await flow.apply(plan)

    assert gateway.writes == 1
    assert first["outcome"] == second["outcome"] == "created"


@pytest.mark.asyncio
async def test_timeout_adopts_exactly_one_new_bug(tmp_path) -> None:
    adopt = (BugSummary(id=CREATED_ID, title=TITLE, status="active", opened_by=ACCOUNT),)
    gateway = Gateway(timeout=True, adopt=adopt)
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft())

    result = await flow.apply(plan)

    assert gateway.writes == 1
    assert result["outcome"] == "created"
    assert result["adopted"] is True
    assert result["bug_id"] == CREATED_ID


@pytest.mark.asyncio
async def test_timeout_with_two_candidates_is_unknown_and_never_resends(tmp_path) -> None:
    adopt = (
        BugSummary(id=CREATED_ID, title=TITLE, status="active", opened_by=ACCOUNT),
        BugSummary(id=CREATED_ID + 1, title=TITLE, status="active", opened_by=ACCOUNT),
    )
    gateway = Gateway(timeout=True, adopt=adopt)
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft())

    with pytest.raises(CommandError) as error:
        await flow.apply(plan)
    assert error.value.code == OperationError.OUTCOME_UNKNOWN
    assert gateway.writes == 1

    with pytest.raises(CommandError):
        await flow.apply(plan)
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_existing_same_title_before_plan_blocks_write_as_duplicate(tmp_path) -> None:
    existing = (BugSummary(id=8000, title=TITLE, status="closed", opened_by="someone"),)
    gateway = Gateway(recent=existing, timeout=True)
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft())

    result = await flow.apply(plan)

    # U6b: the client-side gate never relies on the server's duplicate check.
    assert gateway.writes == 0
    assert result["outcome"] == "duplicate_existing"
    assert result["bug_id"] == 8000
    assert result["matched"] == ["title"]


@pytest.mark.asyncio
async def test_new_same_title_bug_becomes_duplicate_and_never_writes(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)
    plan = await flow.plan_document(draft())

    gateway.recent = [
        BugSummary(id=CREATED_ID + 5, title=TITLE, status="active", opened_by=ACCOUNT)
    ]
    result = await flow.apply(plan)

    assert result["outcome"] == "duplicate_existing"
    assert result["bug_id"] == CREATED_ID + 5
    assert result["matched"] == ["title"]
    assert result["existing"] is True
    assert gateway.writes == 0


def test_help_exposes_create_command() -> None:
    result = CliRunner().invoke(cli, ["qa", "bug", "create", "--help"])

    assert result.exit_code == 0
    assert "--steps" in result.output and "--steps-file" in result.output
    assert "--execute" in result.output and "--plan-out" in result.output


def test_steps_and_steps_file_are_mutually_exclusive() -> None:
    runner = CliRunner()
    result = runner.invoke(
        cli, ["--json", "qa", "bug", "create", "--product-id", "62", "--title", "x"]
    )
    assert result.exit_code == 2
    assert json.loads(result.output)["error"]["code"] == "USAGE_ERROR"


def test_create_plan_out_contains_payload_and_precondition(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    gateway = Gateway()
    flow = service(tmp_path / "store", gateway)

    class FakeOps:
        async def apply(self, plan: object) -> dict[str, object]:  # pragma: no cover
            raise AssertionError("计划模式不得执行")

    class Runtime:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs

        async def __aenter__(self) -> object:
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name="legacy",
                bug_ops=SimpleNamespace(creation=flow),
                ops=FakeOps(),
            )

        async def __aexit__(self, *args: object) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    plan_out = tmp_path / "plan.json"
    steps_file = tmp_path / "steps.txt"
    steps_file.write_text(STEPS, encoding="utf-8")
    result = CliRunner().invoke(
        cli,
        [
            "--json",
            "qa",
            "bug",
            "create",
            "--product-id",
            str(PRODUCT_ID),
            "--project-id",
            str(PROJECT_ID),
            "--title",
            TITLE,
            "--steps-file",
            str(steps_file),
            "--opened-build",
            "296",
            "--plan-out",
            str(plan_out),
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["command"] == "qa.bug.create"
    document = json.loads(plan_out.read_text(encoding="utf-8"))
    assert document["payload"]["openedBuild"] == ["296"]
    assert "existing_bugs" in document["precondition"]
    assert gateway.writes == 0
