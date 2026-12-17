"""Frozen JSON shape contract for the Bug read commands.

`qa bug list`, `qa bug show` and `qa bug export` are the agent-facing contract, so
their field names, nesting and JSON types are asserted against a frozen shape
instead of sample values. Only the shape is compared: values (ids, paths,
timestamps) are allowed to change, the contract is not.

The tests never contact ZenTao and never touch the OS credential store:

* every HTTP request is served by ``httpx.MockTransport``;
* ``ZENTAO_CONFIG_DIR`` is redirected to ``tmp_path`` and the base URL, account
  and backend are passed explicitly, so the host's saved profile is never read;
* the runtime is built with an in-memory session vault and an injected
  credential, so no keyring lookup happens.

The ``raw``/``full`` views are vendor boundaries and are guarded as boundaries
(payload present, secrets redacted, no leaked model fields) rather than being
frozen field by field: their vendor shape is deliberately not modeled.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import CliRunner

from zentao_cli.adapters.config import CredentialSource, ResolvedCredential
from zentao_cli.composition import ApplicationRuntime
from zentao_cli.domain import Profile
from zentao_cli.presentation import bug_commands, cli, execution

_BASE_ARGS = [
    "--json",
    "--base-url",
    "http://zentao.test/zentao",
    "--account",
    "tester",
    "--backend",
    "legacy",
]

_ENVELOPE_KEYS = {"command", "data", "meta", "ok", "schema"}
_ERROR_ENVELOPE_KEYS = {"command", "error", "meta", "ok", "schema"}
_ERROR_KEYS = {"code", "details", "message", "retryable"}

_LIST_SHAPE: dict[str, Any] = {
    "bugs": [
        {
            "assigned_to": "NoneType",
            "id": "int",
            "opened_by": "NoneType",
            "priority": "NoneType",
            "product_id": "int",
            "project_id": "NoneType",
            "severity": "NoneType",
            "status": "str",
            "title": "str",
        }
    ],
    "returned": "int",
}

_CONTEXT_SHAPE: dict[str, Any] = {
    "branch": {"id": "NoneType", "name": "str"},
    "module": {"id": "int", "name": "str"},
    "module_path": [{"id": "int", "name": "str"}],
    "opened_builds": [{"id": "int", "name": "str"}],
    "plan": {"id": "int", "name": "str"},
    "product": {"id": "int", "name": "str"},
    "project": {"id": "int", "name": "str"},
    "resolved_build": {"id": "int", "name": "str"},
    "story": {"id": "int", "name": "str"},
    "task": {"id": "int", "name": "str"},
}

_LIFECYCLE_SHAPE: dict[str, Any] = {
    "assigned_date": "str",
    "assigned_to": {"account": "str", "name": "str"},
    "closed_by": "NoneType",
    "closed_date": "str",
    "last_edited_by": "NoneType",
    "last_edited_date": "str",
    "opened_by": {"account": "str", "name": "str"},
    "opened_date": "str",
    "resolved_by": "NoneType",
    "resolved_date": "str",
}

_OVERVIEW_SHAPE: dict[str, Any] = {
    "bug_type": "str",
    "context": _CONTEXT_SHAPE,
    "counts": {
        "actions": "int",
        "attachments": "int",
        "comments": "int",
        "history_changes": "int",
    },
    "id": "int",
    "lifecycle": _LIFECYCLE_SHAPE,
    "priority": "int",
    "severity": "int",
    "status": "str",
    "title": "str",
}

_METADATA_SHAPE: dict[str, Any] = {
    "attachments": [
        {
            "added_by": "NoneType",
            "added_date": "str",
            "extension": "str",
            "id": "int",
            "raw": {},
            "size": "NoneType",
            "sources": ["str"],
            "title": "str",
            "web_path": "str",
        }
    ],
    "bug_type": "str",
    "context": _CONTEXT_SHAPE,
    "counts": {
        "actions": "int",
        "attachments": "int",
        "comments": "int",
        "history_changes": "int",
    },
    "id": "int",
    "lifecycle": _LIFECYCLE_SHAPE,
    "priority": "int",
    "severity": "int",
    "status": "str",
    "title": "str",
}

_DESCRIPTION_SHAPE: dict[str, Any] = {
    "attachments": [
        {
            "added_by": "NoneType",
            "added_date": "str",
            "extension": "str",
            "id": "int",
            "size": "NoneType",
            "sources": ["str"],
            "title": "str",
            "web_path": "str",
        }
    ],
    "id": "int",
    "steps": "str",
    "steps_markdown": "str",
    "steps_text": "str",
    "title": "str",
}

_TIMELINE_SHAPE: dict[str, Any] = {
    "actions": [
        {
            "action": "str",
            "action_label": "str",
            "actor": {"account": "str", "name": "str"},
            "comment_html": "str",
            "comment_markdown": "str",
            "comment_text": "str",
            "date": "str",
            "extra": "str",
            "extra_text": "str",
            "histories": [],
            "id": "int",
            "image_file_ids": [],
            "target": "NoneType",
        }
    ],
    "id": "int",
    "title": "str",
}

_VIEW_SHAPES: dict[str, dict[str, Any]] = {
    "overview": _OVERVIEW_SHAPE,
    "metadata": _METADATA_SHAPE,
    "description": _DESCRIPTION_SHAPE,
    "timeline": _TIMELINE_SHAPE,
}

_FULL_KEYS = {
    "actions",
    "attachments",
    "bug_type",
    "context",
    "id",
    "lifecycle",
    "priority",
    "severity",
    "status",
    "steps",
    "steps_markdown",
    "steps_text",
    "title",
}

_EXPORT_SHAPE: dict[str, Any] = {
    "failed": [],
    "requested": "int",
    "root": "str",
    "succeeded": "int",
}

_EXPORT_DETAIL_SHAPE: dict[str, Any] = {
    "attachments": "int",
    "bug_id": "int",
    "failed_attachments": [],
    "files": ["str"],
    "output_dir": "str",
}


def _detail_payload(bug_id: int, title: str) -> dict[str, Any]:
    """Vendor payload with one attachment, one action image and one history row."""

    return {
        "title": f"BUG #{bug_id} {title}",
        "productID": "7",
        "productName": "分析产品",
        "modulePath": {"1": {"id": "1", "name": "统计分析"}},
        "bugModule": {"id": "2", "name": "课堂分析"},
        "branchName": "主干",
        "users": {"tester": "测试员", "alice": "爱丽丝"},
        "builds": {"10": "v1.0", "11": "v1.1"},
        "audit": {"passwordHash": "hash-value", "sessionID": "session-value"},
        "bug": {
            "id": str(bug_id),
            "title": title,
            "status": "active",
            "severity": "2",
            "pri": "1",
            "type": "codeerror",
            "product": "7",
            "project": "3",
            "projectName": "教学分析项目",
            "module": "2",
            "plan": "4",
            "planName": "八月迭代",
            "story": "5",
            "storyTitle": "分析课堂质量",
            "task": "6",
            "taskName": "实现统计接口",
            "openedBuild": "10",
            "resolvedBuild": "11",
            "openedBy": "tester",
            "openedDate": "2026-08-01 09:00:00",
            "assignedTo": "alice",
            "assignedDate": "2026-08-02 10:00:00",
            "steps": "<p>执行查询 &amp; 查看结果</p><img src='{10.png}'>",
            "files": {
                "12": {
                    "id": "12",
                    "title": "诊断日志.txt",
                    "extension": "txt",
                    "size": "128",
                    "addedBy": "tester",
                    "addedDate": "2026-08-01 09:01:00",
                    "webPath": "/data/upload/12",
                }
            },
            "vendorOnly": {"keep": [1, 2, 3]},
        },
        "actions": {
            "5": {
                "id": "5",
                "actor": "tester",
                "action": "opened",
                "date": "2026-08-01 09:00:00",
                "comment": "",
                "extra": "",
                "history": [],
            },
            "6": {
                "id": "6",
                "actor": "alice",
                "action": "commented",
                "date": "2026-08-02 11:00:00",
                "comment": "<p>已确认问题，请查看截图。</p><img src='{11.jpg}'>",
                "extra": "补充说明",
                "history": {
                    "20": {
                        "id": "20",
                        "action": "6",
                        "field": "title",
                        "old": "旧标题",
                        "new": "active bug",
                        "diff": "标题已修正",
                    }
                },
            },
        },
    }


def _envelope(data: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"status": "success", "data": json.dumps(data)})


class _Handler:
    """Deterministic vendor fixture; records nothing about the host."""

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("api-getsessionid.json"):
            return _envelope({"sessionName": "zentaosid", "sessionID": "session-123"})
        if path.endswith("user-login.json"):
            return httpx.Response(200, json={"status": "success"})
        if "my-bug-assignedTo" in path:
            page = 2 if path.endswith("-2.json") else 1
            bugs = (
                [{"id": "2", "title": "active bug", "status": "active", "product": "7"}]
                if page == 1
                else [{"id": "1", "title": "fixed bug", "status": "resolved", "product": "7"}]
            )
            return _envelope({"bugs": bugs, "pager": {"recTotal": 2}})
        if "project-bug-" in path:
            item_id = "2" if "project-bug-3-" in path else "4"
            return _envelope(
                {"bugs": {item_id: {"id": item_id, "title": "project bug", "status": "active"}}}
            )
        if "bug-browse-7" in path:
            return _envelope({"bugs": [{"id": "2", "title": "product bug", "status": "active"}]})
        if "bug-view-2.json" in path:
            return _envelope(_detail_payload(2, "active bug"))
        if "bug-view-3.json" in path:
            return _envelope(_detail_payload(3, "second bug"))
        if "bug-view-999.json" in path:
            return httpx.Response(404, json={"error": "not found"})
        if any(item in path for item in ("file-read-10.png", "file-read-11.jpg")):
            return httpx.Response(
                200, content=b"\x89PNG\r\n\x1a\ncontent", headers={"content-type": "image/png"}
            )
        if "file-read-12.txt" in path:
            return httpx.Response(
                200, content=b"diagnostic log", headers={"content-type": "text/plain"}
            )
        if path.endswith("my-profile.json"):
            return _envelope({"user": {"account": "tester", "realname": "Test User"}})
        return httpx.Response(404, json={"error": "not found"})


class _MemorySessionVault:
    """No-op vault so the OS credential store stays out of the test."""

    def __init__(self) -> None:
        self.session = None

    @contextmanager
    def locked(self, profile: Profile, backend: str) -> Iterator[None]:
        del profile, backend
        yield

    def load(self, profile: Profile, backend: str) -> Any:
        del profile, backend
        return self.session

    def store(self, profile: Profile, session: Any) -> None:
        del profile
        self.session = session

    def delete(self, profile: Profile, backend: str) -> bool:
        del profile, backend
        existed = self.session is not None
        self.session = None
        return existed


def _offline_runtime(transport: httpx.BaseTransport) -> type[ApplicationRuntime]:
    class OfflineRuntime(ApplicationRuntime):
        def __init__(self, profile: Profile, *, concurrency: int = 8) -> None:
            super().__init__(
                profile,
                concurrency=concurrency,
                transport=transport,
                credential=ResolvedCredential("test-secret", CredentialSource.ENVIRONMENT),
                session_vault=_MemorySessionVault(),
            )

    return OfflineRuntime


def _shape(value: object) -> object:
    if isinstance(value, dict):
        return {key: _shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_shape(item) for item in value[:1]]
    return type(value).__name__


@pytest.fixture(name="invoke")
def _invoke_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("ZENTAO_CONFIG_DIR", str(tmp_path / "config"))

    def invoke(*args: str) -> tuple[dict[str, Any], int]:
        offline = _offline_runtime(httpx.MockTransport(_Handler()))
        monkeypatch.setattr(execution, "ApplicationRuntime", offline)
        monkeypatch.setattr(bug_commands, "ApplicationRuntime", offline)
        result = CliRunner().invoke(cli, [*_BASE_ARGS, *args])
        return json.loads(result.output), result.exit_code

    return invoke


def test_bug_list_keeps_its_frozen_shape(invoke: Any) -> None:
    payload, code = invoke("qa", "bug", "list", "--scope", "assigned")

    assert code == 0
    assert set(payload) == _ENVELOPE_KEYS
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["ok"] is True
    assert payload["command"] == "qa.bug.list"
    assert set(payload["meta"]) == {"backend", "profile"}
    assert _shape(payload["data"]) == _LIST_SHAPE
    assert payload["data"]["returned"] == len(payload["data"]["bugs"])


@pytest.mark.parametrize(
    "scope,args",
    [("project", ["--project-id", "3"]), ("product", ["--product-id", "7"])],
)
def test_bug_list_scope_variants_share_the_same_shape(
    invoke: Any, scope: str, args: list[str]
) -> None:
    payload, code = invoke("qa", "bug", "list", "--scope", scope, *args)

    assert code == 0, scope
    # Same field set for every scope. Optional vendor fields may legitimately be
    # null for a different scope, so only the field set is frozen here; the
    # full type tree is frozen by `test_bug_list_keeps_its_frozen_shape`.
    assert set(payload["data"]) == set(_LIST_SHAPE)
    assert isinstance(payload["data"]["returned"], int)
    assert set(payload["data"]["bugs"][0]) == set(_LIST_SHAPE["bugs"][0])


@pytest.mark.parametrize("view", sorted(_VIEW_SHAPES))
def test_bug_show_view_keeps_its_frozen_shape(invoke: Any, view: str) -> None:
    payload, code = invoke("qa", "bug", "show", "2", "--view", view)

    assert code == 0, view
    assert payload["command"] == "qa.bug.show"
    assert _shape(payload["data"]) == _VIEW_SHAPES[view]


def test_bug_show_multiple_ids_is_a_list_of_the_same_view_shape(invoke: Any) -> None:
    payload, code = invoke("qa", "bug", "show", "2", "3", "--view", "overview")

    assert code == 0
    assert isinstance(payload["data"], list)
    assert len(payload["data"]) == 2
    assert _shape(payload["data"][0]) == _OVERVIEW_SHAPE


def test_bug_show_full_view_is_the_typed_detail_without_vendor_fields(invoke: Any) -> None:
    payload, code = invoke("qa", "bug", "show", "2", "--view", "full")

    assert code == 0
    assert set(payload["data"]) == _FULL_KEYS
    assert "raw" not in payload["data"]
    assert "fields" not in payload["data"]
    assert "raw" not in payload["data"]["attachments"][0]
    assert "raw" not in payload["data"]["actions"][0]


def test_bug_show_raw_view_stays_a_redacted_vendor_boundary(invoke: Any) -> None:
    payload, code = invoke("qa", "bug", "show", "2", "--view", "raw")

    assert code == 0
    assert set(payload["data"]) == {"vendor"}
    vendor = payload["data"]["vendor"]
    assert vendor["audit"] == {"passwordHash": "<redacted>", "sessionID": "<redacted>"}
    assert vendor["bug"]["vendorOnly"] == {"keep": [1, 2, 3]}


def test_bug_export_omits_details_unless_requested(invoke: Any, tmp_path: Path) -> None:
    payload, code = invoke("qa", "bug", "export", "2", "--output", str(tmp_path / "plain"))

    assert code == 0
    assert payload["command"] == "qa.bug.export"
    assert _shape(payload["data"]) == _EXPORT_SHAPE
    assert "details" not in payload["data"]


def test_bug_export_with_details_keeps_its_frozen_shape(invoke: Any, tmp_path: Path) -> None:
    payload, code = invoke(
        "qa", "bug", "export", "2", "--output", str(tmp_path / "detailed"), "--details"
    )

    assert code == 0
    assert _shape(payload["data"]) == {**_EXPORT_SHAPE, "details": [_EXPORT_DETAIL_SHAPE]}


def test_bug_export_batch_keeps_the_failure_record_shape(invoke: Any, tmp_path: Path) -> None:
    payload, code = invoke(
        "qa", "bug", "export", "2", "999", "--output", str(tmp_path / "batch"), "--details"
    )

    assert code == 0
    assert _shape(payload["data"]) == {
        **_EXPORT_SHAPE,
        "failed": [{"bug_id": "int", "error_type": "str", "message": "str"}],
        "details": [_EXPORT_DETAIL_SHAPE],
    }
    assert payload["data"]["succeeded"] == 1


def test_bug_failure_keeps_the_error_envelope_shape(invoke: Any) -> None:
    payload, code = invoke("qa", "bug", "show", "999")

    assert code != 0
    assert set(payload) == _ERROR_ENVELOPE_KEYS
    assert payload["ok"] is False
    assert set(payload["error"]) == _ERROR_KEYS
