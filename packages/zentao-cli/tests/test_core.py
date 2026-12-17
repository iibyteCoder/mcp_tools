from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from click.testing import CliRunner
from pydantic import ValidationError

from zentao_cli.adapters.config import list_profiles, load_profile, normalize_base_url, save_profile
from zentao_cli.adapters.gateway import ZentaoGateway as ZentaoClient
from zentao_cli.adapters.http import decode_legacy_envelope
from zentao_cli.adapters.probe import probe
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.application.services import RawService
from zentao_cli.domain import ApiError, ConfigurationError, ExportError, Profile
from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.bugs.adapters.content import file_references, html_to_markdown
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.documents import render_bug_documents
from zentao_cli.modules.bugs.evidence import export_bug, export_bugs
from zentao_cli.modules.bugs.models import BugQuery, BugScope, BugStatus
from zentao_cli.modules.bugs.service import BugQueryService
from zentao_cli.modules.catalog.adapters import CatalogGateway
from zentao_cli.modules.catalog.builds import BuildQuery
from zentao_cli.presentation import cli


def _envelope(data: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"status": "success", "data": json.dumps(data)})


def _detail_payload() -> dict[str, Any]:
    return {
        "title": "BUG #2 active bug",
        "productID": "7",
        "productName": "分析产品",
        "modulePath": {"1": {"id": "1", "name": "统计分析"}},
        "bugModule": {"id": "2", "name": "课堂分析"},
        "branchName": "主干",
        "users": {"tester": "测试员", "alice": "爱丽丝"},
        "builds": {"10": "v1.0", "11": "v1.1"},
        "audit": {"passwordHash": "hash-value", "sessionID": "session-value"},
        "bug": {
            "id": "2",
            "title": "active bug",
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


class LegacyHandler:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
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
            return _envelope(_detail_payload())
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
        if path.endswith("project-all.json"):
            return _envelope({"projects": {"3": "教学项目"}})
        if path.endswith("product-all.json"):
            return _envelope({"products": {"7": {"id": "7", "name": "分析产品", "line": "2"}}})
        if "project-build-3.json" in path:
            return _envelope({"builds": {"296": "v1.1.1"}})
        return httpx.Response(404, json={"error": "not found"})


def _client(handler: LegacyHandler | None = None, *, concurrency: int = 8) -> ZentaoClient:
    return ZentaoClient(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler or LegacyHandler()),
        concurrency=concurrency,
    )


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("192.168.1.244/zentao", "http://192.168.1.244/zentao"),
        ("http://host/zentao/user-login.html", "http://host/zentao"),
        ("https://host/zentao/api.php/v1/tokens", "https://host/zentao"),
    ],
)
def test_normalize_base_url(value: str, expected: str) -> None:
    assert normalize_base_url(value) == expected


def test_profile_rejects_invalid_timeout_and_extra_field() -> None:
    with pytest.raises(ValidationError):
        Profile(timeout=0)
    with pytest.raises(ValidationError):
        Profile.model_validate({"unexpected": True})


def test_normalize_base_url_rejects_unsupported_scheme() -> None:
    with pytest.raises(ConfigurationError):
        normalize_base_url("file:///tmp/zentao")


def test_profile_round_trip_without_secret(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    profile = Profile(
        name="company",
        base_url="http://host/zentao/user-login.html",
        account="alice",
        backend="legacy",
        timeout=9,
        verify_tls=False,
    )
    save_profile(profile, make_default=True, path=path)
    assert load_profile(path=path) == profile
    assert "password" not in path.read_text(encoding="utf-8").lower()
    assert list_profiles(path) == ["company"]


def test_bug_query_requires_matching_scope_ids() -> None:
    with pytest.raises(ValidationError, match="project_id"):
        BugQuery(scope=BugScope.PROJECT)
    with pytest.raises(ValidationError, match="mine"):
        BugQuery(project_ids=(3,))


def test_decode_legacy_double_encoded_envelope() -> None:
    assert decode_legacy_envelope(_envelope({"value": 7})) == {"value": 7}


def test_decode_legacy_rejects_failure() -> None:
    with pytest.raises(ApiError, match="denied"):
        decode_legacy_envelope(httpx.Response(200, json={"status": "fail", "reason": "denied"}))


def test_api_error_does_not_expose_session_query() -> None:
    request = httpx.Request("GET", "http://host/zentao/test.json?zentaosid=secret")
    with pytest.raises(ApiError) as captured:
        decode_legacy_envelope(httpx.Response(500, request=request))
    assert "secret" not in str(captured.value)


@pytest.mark.asyncio
async def test_legacy_authentication_and_profile() -> None:
    async with _client() as client:
        assert client.backend_name == "legacy"
        identity = await client.me()
        assert identity.account == "tester"
        assert identity.display_name == "Test User"
        assert client.http.cookies.get("zentaosid") == "session-123"


@pytest.mark.asyncio
async def test_auto_pagination_and_limit() -> None:
    handler = LegacyHandler()
    async with _client(handler) as client:
        bugs = await BugGateway(client).bugs(BugQuery(page_size=1, limit=2))
    assert [bug.id for bug in bugs] == [2, 1]
    assert sum("my-bug-assignedTo" in path for _, path in handler.requests) == 2


@pytest.mark.asyncio
async def test_status_filter_uses_normalized_model() -> None:
    async with _client() as client:
        bugs = await BugGateway(client).bugs(
            BugQuery(page_size=2, statuses=(BugStatus.ACTIVE,), keywords="ACTIVE")
        )
    assert [bug.id for bug in bugs] == [2]


@pytest.mark.asyncio
async def test_filter_does_not_stop_unknown_total_pagination_early() -> None:
    base = LegacyHandler()
    requested_pages: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "my-bug-assignedTo" not in request.url.path:
            return base(request)
        requested_pages.append(request.url.path)
        if request.url.path.endswith("-1.json"):
            return _envelope({"bugs": [{"id": "1", "title": "skip", "status": "resolved"}]})
        if request.url.path.endswith("-2.json"):
            return _envelope({"bugs": [{"id": "2", "title": "keep", "status": "active"}]})
        return _envelope({"bugs": []})

    client = ZentaoClient(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
    )
    async with client:
        bugs = await BugGateway(client).bugs(BugQuery(page_size=1, statuses=(BugStatus.ACTIVE,)))
    assert [bug.id for bug in bugs] == [2]
    assert len(requested_pages) == 3


@pytest.mark.asyncio
async def test_project_and_product_scopes() -> None:
    async with _client() as client:
        projects = await BugGateway(client).bugs(BugQuery(scope="project", project_ids=(3,)))
        products = await BugGateway(client).bugs(BugQuery(scope="product", product_ids=(7,)))
    assert projects[0].title == "project bug"
    assert products[0].title == "product bug"


@pytest.mark.asyncio
async def test_multiple_projects_are_merged_through_async_iterator() -> None:
    async with _client(concurrency=2) as client:
        projects = await BugGateway(client).bugs(BugQuery(scope="project", project_ids=(3, 4)))
    assert {bug.id for bug in projects} == {2, 4}


@pytest.mark.asyncio
async def test_catalogs_normalize_mapping_payloads() -> None:
    async with _client() as client:
        projects = await CatalogGateway(client).projects()
        products = await CatalogGateway(client).products()
        builds = await CatalogGateway(client).builds(BuildQuery(project_id=3))
    assert projects[0].id == 3 and projects[0].name == "教学项目"
    assert products[0].id == 7 and products[0].line == 2
    assert builds[0].model_dump() == {
        "id": "296",
        "name": "v1.1.1",
        "project_id": 3,
        "product_id": None,
    }


@pytest.mark.asyncio
async def test_bug_detail_and_streaming_file_download(tmp_path: Path) -> None:
    target = tmp_path / "image.png"
    async with _client() as client:
        detail = await BugGateway(client).bug(2)
        result = await BugGateway(client).download_file(10, "png", target)
    assert detail.id == 2 and detail.actions[0].action == "opened"
    assert detail.raw == _detail_payload()
    assert detail.context.product.name == "分析产品"
    assert detail.context.project.name == "教学分析项目"
    assert [item.name for item in detail.context.module_path] == ["统计分析"]
    assert detail.actions[1].actor.name == "爱丽丝"
    assert detail.actions[1].comment_text == "已确认问题，请查看截图。"
    assert detail.actions[1].histories[0].old == "旧标题"
    assert {item.id for item in detail.attachments} == {10, 11, 12}
    assert next(item for item in detail.attachments if item.id == 11).sources == ("action:6",)
    assert next(item for item in detail.attachments if item.id == 12).title == "诊断日志.txt"
    assert result.size > 8 and result.content_type == "image/png"
    assert target.read_bytes().startswith(b"\x89PNG")
    assert not (tmp_path / ".image.png.part").exists()


@pytest.mark.asyncio
async def test_raw_get_rejects_absolute_url() -> None:
    async with _client() as client:
        with pytest.raises(ConfigurationError):
            await RawService(client).get("http://evil.test/data", {}, view="full")


def test_file_references_are_ordered_and_deduplicated() -> None:
    assert file_references(
        "{10.png} x /zentao/file-read-11.JPG again /zentao/file-read-10.png"
    ) == (
        (10, "png"),
        (11, "jpg"),
    )


def test_html_to_markdown_preserves_text_and_image_link() -> None:
    result = html_to_markdown(
        "<p>Step &amp; detail<img src='/zentao/file-read-10.png'>"
        "<img src='/zentao/file-read-11.jpg'></p>"
    )
    assert "Step & detail" in result
    assert "attachments/10.png" in result
    assert "Step & detail\n\n![禅道附件 10]" in result
    assert "attachments/10.png)\n\n![禅道附件 11]" in result


def test_timeline_hides_diff_column_only_when_every_diff_is_empty() -> None:
    payload = json.loads(json.dumps(_detail_payload()))
    payload["actions"]["6"]["history"]["20"]["diff"] = ""

    timeline = render_bug_documents(build_bug_detail(payload))["timeline.md"]

    assert "| 字段 | 原值 | 新值 |" in timeline
    assert "| 差异 |" not in timeline


@pytest.mark.asyncio
async def test_export_writes_verified_bundle(tmp_path: Path) -> None:
    async with _client() as client:
        result = await export_bug(BugGateway(client), 2, tmp_path)
    manifest = json.loads((result.output_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "zentao-bug-export/v7"
    assert result.attachments == 3
    assert (result.output_dir / "attachments" / "10.png").is_file()
    assert (result.output_dir / "attachments" / "11.jpg").is_file()
    assert (result.output_dir / "attachments" / "12.txt").is_file()
    raw = json.loads((result.output_dir / "raw.json").read_text(encoding="utf-8"))
    metadata = json.loads((result.output_dir / "metadata.json").read_text(encoding="utf-8"))
    readme = (result.output_dir / "README.md").read_text(encoding="utf-8")
    description = (result.output_dir / "description.md").read_text(encoding="utf-8")
    timeline = (result.output_dir / "timeline.md").read_text(encoding="utf-8")
    expected_raw = _detail_payload()
    expected_raw["audit"] = {
        "passwordHash": "<redacted>",
        "sessionID": "<redacted>",
    }
    assert raw == expected_raw
    assert set(metadata) == {
        "id",
        "title",
        "status",
        "severity",
        "priority",
        "bug_type",
        "context",
        "lifecycle",
        "attachments",
        "counts",
    }
    assert metadata["counts"] == {
        "actions": 2,
        "comments": 1,
        "history_changes": 1,
        "attachments": 3,
    }
    assert "description.md" in readme and "timeline.md" in readme and "raw.json" in readme
    assert "执行查询" in description and "已确认问题" not in description
    assert "# Bug #2：active bug" in description
    assert "# Bug #2：active bug" in timeline
    assert description.count("active bug") == 1
    assert timeline.count("active bug") == 2  # 标题一次，字段变更新值一次。
    assert "## 相关附件" not in description
    assert "1. `2026-08-01 09:00:00`，由 **测试员（tester）** 创建。" in timeline
    assert "2. `2026-08-02 11:00:00`，由 **爱丽丝（alice）** 添加评论。" in timeline
    assert "> 已确认问题，请查看截图。" in timeline
    assert "<summary>字段变更（1 项）</summary>" in timeline
    assert "| 字段 | 原值 | 新值 | 差异 |" in timeline
    assert "标题已修正" in timeline
    assert "旧标题" in timeline and "vendorOnly" not in timeline
    assert "vendorOnly" not in readme and "vendorOnly" in json.dumps(raw, ensure_ascii=False)
    assert not (result.output_dir / "bug.md").exists()
    assert not (result.output_dir / "bug.json").exists()


@pytest.mark.asyncio
async def test_batch_export_keeps_success_when_one_bug_fails(tmp_path: Path) -> None:
    async with _client() as client:
        result = await export_bugs(BugGateway(client), (2, 999), tmp_path)
    assert [item.bug_id for item in result.succeeded] == [2]
    assert [item.bug_id for item in result.failed] == [999]


@pytest.mark.asyncio
async def test_export_refuses_nonempty_target(tmp_path: Path) -> None:
    target = tmp_path / "2"
    target.mkdir()
    (target / "mine.txt").write_text("keep", encoding="utf-8")
    async with _client() as client:
        with pytest.raises(ExportError):
            await export_bug(BugGateway(client), 2, tmp_path)


@pytest.mark.asyncio
async def test_export_overwrite_preserves_unowned_files(tmp_path: Path) -> None:
    target = tmp_path / "2"
    target.mkdir()
    (target / "obsolete.txt").write_text("old", encoding="utf-8")
    async with _client() as client:
        result = await export_bug(BugGateway(client), 2, tmp_path, overwrite=True)
    assert result.output_dir == target
    assert (target / "obsolete.txt").read_text(encoding="utf-8") == "old"
    assert (target / "README.md").is_file()
    assert not list(tmp_path.glob(".2.*.backup"))


@pytest.mark.asyncio
async def test_export_retries_transient_windows_directory_replace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "2"
    target.mkdir()
    (target / "obsolete.txt").write_text("old", encoding="utf-8")
    original_replace = Path.replace
    attempts = {"backup": 0, "commit": 0}

    def transient_replace(source: Path, destination: Path) -> Path:
        destination = Path(destination)
        if source == target and destination.name.endswith(".backup"):
            attempts["backup"] += 1
            if attempts["backup"] == 1:
                raise PermissionError("simulated Windows sharing violation")
        elif source.parent == tmp_path and source.name.endswith(".part") and destination == target:
            attempts["commit"] += 1
            if attempts["commit"] == 1:
                raise PermissionError("simulated Windows sharing violation")
        return original_replace(source, destination)

    monkeypatch.setattr(Path, "replace", transient_replace)
    async with _client() as client:
        result = await export_bug(BugGateway(client), 2, tmp_path, overwrite=True)

    assert result.output_dir == target
    assert attempts == {"backup": 2, "commit": 2}
    assert (target / "README.md").is_file()
    assert (target / "obsolete.txt").read_text(encoding="utf-8") == "old"
    assert not list(tmp_path.glob(".2.*.part"))
    assert not list(tmp_path.glob(".2.*.backup"))


@pytest.mark.asyncio
async def test_export_isolates_failed_attachment_and_keeps_complete_documents(
    tmp_path: Path,
) -> None:
    base = LegacyHandler()

    def handler(request: httpx.Request) -> httpx.Response:
        if "file-read-11.jpg" in request.url.path:
            return httpx.Response(500, request=request)
        return base(request)

    client = ZentaoClient(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
    )
    async with client:
        result = await export_bug(BugGateway(client), 2, tmp_path)
    assert result.attachments == 2
    assert [(item.id, item.extension) for item in result.failed_attachments] == [(11, "jpg")]
    manifest = json.loads((tmp_path / "2" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["attachment_failures"][0]["message"].endswith("HTTP 500")
    assert (tmp_path / "2" / "README.md").is_file()
    assert (tmp_path / "2" / "raw.json").is_file()
    assert not list(tmp_path.glob(".2.*.part"))


@pytest.mark.asyncio
async def test_bug_details_obeys_concurrency_limit() -> None:
    active = 0
    maximum = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal active, maximum
        if "bug-view-" in request.url.path:
            active += 1
            maximum = max(maximum, active)
            await asyncio.sleep(0.01)
            active -= 1
            bug_id = request.url.path.split("bug-view-")[1].split(".")[0]
            return _envelope({"bug": {"id": bug_id, "title": "x"}, "actions": []})
        return LegacyHandler()(request)

    client = ZentaoClient(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        concurrency=2,
    )
    async with client:
        details = await BugGateway(client).bug_details((1, 2, 3, 4))
    assert len(details) == 4
    assert maximum == 2


def test_cli_show_supports_full_and_raw_views_in_response_envelope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Runtime:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs
            self.client = _client()

        async def __aenter__(self) -> ZentaoApplication:
            await self.client.connect()
            return ZentaoApplication(
                self.client,
                BugQueryService(BugGateway(self.client)),
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
                None,
            )

        async def __aexit__(self, *args: object) -> None:
            del args
            await self.client.close()

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    runner = CliRunner()
    common = ["--base-url", "http://zentao.test/zentao", "--account", "tester", "--json"]

    structured_result = runner.invoke(cli, [*common, "qa", "bug", "show", "2", "--view", "full"])
    assert structured_result.exit_code == 0, structured_result.output
    structured = json.loads(structured_result.output)
    assert "raw" not in structured["data"]
    assert structured["data"]["actions"][1]["comment_text"] == "已确认问题，请查看截图。"
    assert structured["data"]["actions"][1]["histories"][0]["old"] == "旧标题"

    raw_result = runner.invoke(cli, [*common, "qa", "bug", "show", "2", "--view", "raw"])
    assert raw_result.exit_code == 0, raw_result.output
    expected_raw = _detail_payload()
    expected_raw["audit"] = {
        "passwordHash": "<redacted>",
        "sessionID": "<redacted>",
    }
    assert json.loads(raw_result.output)["data"]["vendor"] == expected_raw


def _resolve_cli() -> list[str]:
    installed = shutil.which("zentao-cli")
    if installed:
        return [installed]
    if os.environ.get("CLI_ANYTHING_FORCE_INSTALLED") == "1":
        raise RuntimeError("zentao-cli is not installed on PATH")
    return [sys.executable, "-m", "zentao_cli"]


def test_cli_help_subprocess() -> None:
    result = subprocess.run(_resolve_cli() + ["--help"], capture_output=True, text=True, check=True)
    assert "project" in result.stdout and "product" in result.stdout and "qa" in result.stdout


@contextmanager
def _probe_server() -> Generator[str, None, None]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path.endswith("user-login.html"):
                body = b"<script src='all.js?v=12.4.2'></script>"
            else:
                body = json.dumps(
                    {"status": "success", "data": json.dumps({"sessionID": "x"})}
                ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/zentao"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_cli_probe_json_subprocess(tmp_path: Path) -> None:
    with _probe_server() as url:
        env = {**os.environ, "ZENTAO_CONFIG_DIR": str(tmp_path)}
        result = subprocess.run(
            _resolve_cli() + ["--base-url", url, "--json", "system", "server", "probe"],
            capture_output=True,
            encoding="utf-8",
            check=True,
            env=env,
        )
    payload = json.loads(result.stdout)
    assert payload["data"]["reachable"] is True and payload["data"]["version"] == "12.4.2"


@contextmanager
def _workflow_server() -> Generator[str, None, None]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if "api-getsessionid.json" in self.path:
                payload: Any = {"sessionID": "session-secret", "sessionName": "zentaosid"}
            elif "bug-view-70455.json" in self.path:
                payload = {
                    "bug": {
                        "id": "70455",
                        "title": "测试 Bug",
                        "status": "active",
                        "project": "494",
                        "product": "62",
                    },
                    "builds": {"296": "v1.1.1"},
                }
            elif "my-profile.json" in self.path:
                payload = {
                    "user": {
                        "id": "7",
                        "account": "tester",
                        "realname": "测试用户",
                        "passwordHash": "hash-value",
                        "ip": "192.0.2.1",
                    }
                }
            else:
                body = b"<script src='all.js?v=12.4.2'></script>"
                self._write(body)
                return
            body = json.dumps(
                {"status": "success", "data": json.dumps(payload, ensure_ascii=False)},
                ensure_ascii=False,
            ).encode()
            self._write(body)

        def do_POST(self) -> None:  # noqa: N802
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length:
                self.rfile.read(content_length)
            self._write(json.dumps({"status": "success"}).encode())

        def _write(self, body: bytes) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/zentao"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_console_entrypoint_propagates_structured_application_failure(tmp_path: Path) -> None:
    with _workflow_server() as url:
        env = {
            **os.environ,
            "ZENTAO_CONFIG_DIR": str(tmp_path),
            "ZENTAO_PASSWORD": "secret",
        }
        result = subprocess.run(
            _resolve_cli()
            + [
                "--base-url",
                url,
                "--account",
                "tester",
                "--backend",
                "legacy",
                "--json",
                "qa",
                "bug",
                "resolve",
                "70455",
                "--plan",
                "--resolution",
                "fixed",
                "--build",
                "missing",
            ],
            capture_output=True,
            encoding="utf-8",
            check=False,
            env=env,
        )

    payload = json.loads(result.stdout)
    assert result.returncode != 0
    assert payload["ok"] is False
    assert payload["error"]["code"] == "BUILD_NOT_ALLOWED", payload


@pytest.mark.parametrize("attachments", ["none", "all"])
def test_installed_cli_export_refresh_preserves_local_records(tmp_path: Path, attachments: str):
    """Exercise the real PATH executable against a loopback-only fake server."""
    target = tmp_path / "bugs/70455"
    target.mkdir(parents=True)
    assets = {
        "current-fact.md": b"facts",
        "resolve-actual-fix-plan.json": b"frozen plan",
        "evidence/nested/proof.bin": bytes(range(256)),
        "attachments/old.png": b"old proof",
    }
    for name, content in assets.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    with _workflow_server() as url:
        result = subprocess.run(
            _resolve_cli()
            + [
                "--base-url",
                url,
                "--account",
                "tester",
                "--backend",
                "legacy",
                "--json",
                "qa",
                "bug",
                "export",
                "70455",
                "--output",
                str(target.parent),
                "--attachments",
                attachments,
                "--overwrite",
            ],
            capture_output=True,
            encoding="utf-8",
            timeout=40,
            env={
                **os.environ,
                "ZENTAO_CONFIG_DIR": str(tmp_path / "config"),
                "ZENTAO_PASSWORD": "fixture-secret",
            },
        )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["data"]["succeeded"] == 1
    for name, content in assets.items():
        assert (target / name).read_bytes() == content
    assert (target / "README.md").is_file()


def test_doctor_subprocess_emits_only_whitelisted_identity(tmp_path: Path) -> None:
    with _workflow_server() as url:
        env = {
            **os.environ,
            "ZENTAO_CONFIG_DIR": str(tmp_path),
            "ZENTAO_PASSWORD": "secret",
        }
        result = subprocess.run(
            _resolve_cli()
            + [
                "--base-url",
                url,
                "--account",
                "tester",
                "--backend",
                "legacy",
                "--json",
                "system",
                "doctor",
            ],
            capture_output=True,
            encoding="utf-8",
            check=True,
            env=env,
        )

    payload = json.loads(result.stdout)
    assert payload["data"]["identity"] == {
        "id": 7,
        "account": "tester",
        "display_name": "测试用户",
    }
    assert "hash-value" not in result.stdout
    assert "192.0.2.1" not in result.stdout


def test_config_show_does_not_emit_password(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "ZENTAO_CONFIG_DIR": str(tmp_path),
        "ZENTAO_PASSWORD": "never-print-this",
    }
    result = subprocess.run(
        _resolve_cli()
        + [
            "--base-url",
            "http://host/zentao",
            "--account",
            "alice",
            "--json",
            "system",
            "profile",
            "show",
        ],
        capture_output=True,
        encoding="utf-8",
        check=True,
        env=env,
    )
    assert "never-print-this" not in result.stdout


@pytest.mark.asyncio
async def test_probe_api_directly() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("user-login.html"):
            return httpx.Response(200, text="all.js?v=12.4.2")
        return _envelope({"sessionID": "x"})

    result = await probe(
        Profile(base_url="http://host/zentao"), transport=httpx.MockTransport(handler)
    )
    assert result.reachable is True and result.backend == "legacy"
