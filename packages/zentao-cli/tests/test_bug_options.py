"""Read-only Bug creation form discovery: parsing, defaults and CLI shape."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from click.testing import CliRunner

from zentao_cli.domain import ApiError, CommandError
from zentao_cli.modules.bugs.adapters.content import select_options
from zentao_cli.modules.bugs.adapters.creation import (
    LegacyBugCreationAdapter,
    build_assignables,
    build_form_options,
)
from zentao_cli.modules.bugs.creation_discovery import BugCreationService
from zentao_cli.modules.bugs.creation_models import BugFormOptions
from zentao_cli.modules.bugs.enums import AssigneeEvidence, BugPriority, BugSeverity
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.presentation.cli import cli

# Shapes captured from the live ZenTao 12.4.2 form endpoints (20261215).
FIELD_OPTIONS = {
    "modules": {"0": "/", "3874": "/视频查看/视频录播查看"},
    "categories": {
        "": "",
        "codeerror": "代码错误",
        "config": "配置相关",
        "designdefect": "设计缺陷",
        "suggest": "优化建议",
    },
    "versions": {"": "", "trunk": "主干", "259": "1.0"},
    "severities": {"1": "1", "2": "2", "3": "3", "4": "4"},
    "priorities": ["", "1", "2", "3", "4"],
}
ASSIGNEES_HTML = """<select name='assignedTo' id='assignedTo' class="form-control">
<option value='' selected='selected' title='' data-keys=' '></option>
<option value='chenw' title='C:陈薇' data-keys='c:chenwei ccw'>C:陈薇</option>
<option value='songmd' title='S:宋梦迪' data-keys='s:songmengdi ssmd'>S:宋梦迪</option>
<option value='amp' title='A:甲&amp;乙'>A:甲&amp;乙</option>
</select>
"""


class FakeFormPort:
    backend_name = "legacy"

    def __init__(
        self,
        form: BugFormOptions | None = None,
        people: tuple[PersonReference, ...] = (),
        *,
        people_error: Exception | None = None,
    ) -> None:
        self.form = form or build_form_options(FIELD_OPTIONS)
        self.people = people
        self.people_error = people_error
        self.calls: list[tuple[str, int, int | None]] = []

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        self.calls.append(("form_options", product_id, project_id))
        return self.form

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        self.calls.append(("assignables", product_id, project_id))
        if self.people_error is not None:
            raise self.people_error
        return self.people


def test_select_options_skips_placeholder_and_decodes_entities() -> None:
    options = select_options(ASSIGNEES_HTML)

    assert [option.value for option in options] == ["chenw", "songmd", "amp"]
    assert options[0].label == "C:陈薇"
    assert options[2].label == "A:甲&乙"


@pytest.mark.parametrize("content", ["", "<div>没有 select</div>", "<select><option>"])
def test_select_options_degrades_on_foreign_markup(content: str) -> None:
    assert select_options(content) == ()


def test_build_form_options_keeps_server_values_open() -> None:
    options = build_form_options(FIELD_OPTIONS)

    assert [item.value for item in options.types] == [
        "codeerror",
        "config",
        "designdefect",
        "suggest",
    ]
    # The empty vendor value is a placeholder, never an offered option.
    assert [item.value for item in options.versions] == ["trunk", "259"]
    assert [item.value for item in options.priorities] == ["1", "2", "3", "4"]
    assert options.modules == (
        options.modules[0],
        options.modules[1],
    )
    assert options.modules[0].id == 0 and options.modules[0].name == "/"
    assert options.truncated == ()


def test_build_assignables_uses_readable_names() -> None:
    people = build_assignables(ASSIGNEES_HTML)

    assert [person.account for person in people] == ["chenw", "songmd", "amp"]
    assert [person.name for person in people] == ["陈薇", "宋梦迪", "甲&乙"]


async def test_options_prefers_documented_defaults_offered_by_server() -> None:
    people = build_assignables(ASSIGNEES_HTML)
    service = BugCreationService(FakeFormPort(people=people))

    options = await service.options(62, 369)

    assert options.product_id == 62 and options.project_id == 369
    assert options.defaults.type == "codeerror"
    assert options.defaults.version == "trunk"
    assert options.defaults.severity is BugSeverity.LEVEL_3
    assert options.defaults.priority is BugPriority.LEVEL_3
    assert options.assignee_evidence is AssigneeEvidence.FORM_SELECT
    assert options.assignees[0].account == "chenw"


async def test_unknown_server_type_is_preserved_and_becomes_the_default() -> None:
    data = {
        **FIELD_OPTIONS,
        "categories": {"新类型": "新类型", "suggest": "优化建议"},
        "versions": {"自定义版本": "自定义版本"},
    }
    port = FakeFormPort(build_form_options(data), (PersonReference(account="a", name="A"),))

    options = await BugCreationService(port).options(62)

    assert [item.value for item in options.types] == ["新类型", "suggest"]
    assert options.defaults.type == "新类型"
    assert options.defaults.version == "自定义版本"
    assert options.project_id is None


async def test_assignee_failure_degrades_instead_of_aborting() -> None:
    port = FakeFormPort(people_error=ApiError("assignee endpoint failed"))

    options = await BugCreationService(port).options(62, 369)

    assert options.assignees == ()
    assert options.assignee_evidence is AssigneeEvidence.UNAVAILABLE
    assert options.types, "form options must survive an unavailable people list"


async def test_empty_people_list_is_reported_as_unavailable() -> None:
    options = await BugCreationService(FakeFormPort(people=())).options(62)

    assert options.assignees == ()
    assert options.assignee_evidence is AssigneeEvidence.UNAVAILABLE


async def test_options_reject_non_legacy_backend_and_invalid_scope() -> None:
    port = FakeFormPort()
    port.backend_name = "rest-v1"
    with pytest.raises(CommandError) as unsupported:
        await BugCreationService(port).options(62)
    assert unsupported.value.code == "CAPABILITY_UNAVAILABLE"

    with pytest.raises(CommandError) as invalid:
        await BugCreationService(FakeFormPort()).options(0)
    assert invalid.value.code == "INVALID_FORM_SCOPE"


class RecordingSession:
    """Minimal LegacySessionPort stand-in that records every request method."""

    def __init__(self, handler) -> None:
        self.methods: list[str] = []
        self.paths: list[str] = []
        self.http = httpx.AsyncClient(
            base_url="https://zentao.test/", transport=httpx.MockTransport(handler)
        )

    def session_params(self, extra=None) -> dict[str, str]:
        params = {"zentaosid": "session-id"}
        params.update(extra or {})
        return params


async def test_adapter_reads_both_endpoints_with_get_only() -> None:
    methods: list[str] = []
    paths: list[str] = []

    def handle(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        paths.append(request.url.path)
        if "ajaxGetBugFieldOptions" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": json.dumps(FIELD_OPTIONS, ensure_ascii=False),
                },
            )
        return httpx.Response(200, text=ASSIGNEES_HTML)

    session = RecordingSession(handle)
    adapter = LegacyBugCreationAdapter(session)  # type: ignore[arg-type]

    data = await adapter.form_options(62, 369)
    with_project = await adapter.assignables_html(62, 369)
    without_project = await adapter.assignables_html(62, 0)
    await session.http.aclose()

    assert set(methods) == {"GET"}
    assert paths == [
        "/bug-ajaxGetBugFieldOptions-62-369.json",
        "/bug-ajaxLoadAssignedTo-369.json",
        "/bug-ajaxLoadProjectTeamMembers-62.json",
    ]
    assert data["categories"]["suggest"] == "优化建议"
    assert with_project == without_project == ASSIGNEES_HTML
    assert len(build_assignables(with_project)) == 3


@pytest.mark.parametrize("enveloped", [False, True])
async def test_adapter_accepts_bare_and_enveloped_option_payloads(enveloped: bool) -> None:
    body = (
        {"status": "success", "data": json.dumps(FIELD_OPTIONS, ensure_ascii=False)}
        if enveloped
        else FIELD_OPTIONS
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(200, json=body)

    session = RecordingSession(handle)
    data = await LegacyBugCreationAdapter(session).form_options(62, 369)  # type: ignore[arg-type]
    await session.http.aclose()

    assert data["categories"]["suggest"] == "优化建议"
    assert build_form_options(data).types[0].value == "codeerror"


async def test_adapter_rejects_non_object_option_payload() -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "an", "object"])

    session = RecordingSession(handle)
    with pytest.raises(ApiError):
        await LegacyBugCreationAdapter(session).form_options(62, 369)  # type: ignore[arg-type]
    await session.http.aclose()


def test_help_exposes_options_command() -> None:
    result = CliRunner().invoke(cli, ["qa", "bug", "options", "--help"])

    assert result.exit_code == 0
    assert "--product-id" in result.output
    assert "--project-id" in result.output


def test_missing_product_id_is_a_usage_error() -> None:
    result = CliRunner().invoke(cli, ["--json", "qa", "bug", "options"])

    assert result.exit_code == 2
    assert json.loads(result.output)["error"]["code"] == "USAGE_ERROR"


def test_options_command_returns_creation_envelope(monkeypatch, tmp_path: Path) -> None:
    people = build_assignables(ASSIGNEES_HTML)

    class FakeCreation:
        async def options(self, product_id: int, project_id: int | None):
            return await BugCreationService(FakeFormPort(people=people)).options(
                product_id, project_id
            )

    class Runtime:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self):
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name="legacy",
                bug_creation=FakeCreation(),
            )

        async def __aexit__(self, *args) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    result = CliRunner().invoke(
        cli,
        ["--json", "qa", "bug", "options", "--product-id", "62", "--project-id", "369"],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["command"] == "qa.bug.options"
    data = payload["data"]
    assert data["product_id"] == 62 and data["project_id"] == 369
    assert "suggest" in [item["value"] for item in data["types"]]
    assert data["defaults"] == {
        "type": "codeerror",
        "version": "trunk",
        "severity": 3,
        "priority": 3,
    }
    assert data["assignee_evidence"] == "form-select"
    assert data["assignees"][0] == {"account": "chenw", "name": "陈薇"}
