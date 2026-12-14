from __future__ import annotations

from html import escape

import httpx
import pytest
from click.testing import CliRunner

from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.domain import CommandError
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.adapters.legacy import LegacyBugAdapter
from zentao_cli.presentation import cli


def test_comment_command_exposes_plan_and_file_input() -> None:
    result = CliRunner().invoke(cli, ["qa", "bug", "comment", "--help"])
    assert result.exit_code == 0
    assert "--body-file" in result.output
    assert "--plan-file" in result.output
    assert "--attachment" in result.output


def test_assign_command_requires_stable_account_and_defaults_to_plan() -> None:
    result = CliRunner().invoke(cli, ["qa", "bug", "assign", "--help"])
    assert result.exit_code == 0
    assert "--assignee" in result.output
    assert "--execute" in result.output
    assert "显示名称" in result.output


async def test_comment_adapter_only_posts_comment_and_uid() -> None:
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"status": "success", "data": 7})

    async with httpx.AsyncClient(
        base_url="https://zentao.test/", transport=httpx.MockTransport(handle)
    ) as http:
        backend = LegacySessionBackend(http)
        await LegacyBugAdapter(backend).comment_bug(7, "中文 & 证据", "abc123", (23,))
    from urllib.parse import parse_qs

    assert requests[0].url.path == "/bug-edit-7-true.json"
    assert parse_qs(requests[0].content.decode()) == {
        "comment": ['<p>中文 &amp; 证据</p><p><img src="/file-read-23.png" /></p>'],
        "uid": ["abc123"],
    }


@pytest.mark.parametrize(
    "response",
    [
        {"error": 0, "url": "/zentao/file-read-42.png"},
        {"status": "success", "data": "https://zentao.test/zentao/file-read-42.png"},
    ],
)
async def test_upload_accepts_editor_and_api_success_responses(response):
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json=response)

    async with httpx.AsyncClient(
        base_url="https://zentao.test/", transport=httpx.MockTransport(handle)
    ) as http:
        result = await LegacyBugAdapter(LegacySessionBackend(http)).upload_image(
            "证据.png", b"\x89PNG\r\n\x1a\n123", "abc"
        )
    assert result == {"id": 42, "extension": "png"}
    assert requests[0].url.path == "/file-ajaxUpload-abc.json"
    assert b'name="imgFile"' in requests[0].content
    assert len(requests) == 1


def detail(actions=(), status="resolved"):
    return build_bug_detail(
        {
            "bug": {"id": "7", "title": "示例", "status": status, "assignedTo": "alice"},
            "actions": {
                str(i): {"id": str(i), "actor": "alice", "action": "commented", "comment": body}
                for i, body in actions
            },
            "users": {"alice": "Alice"},
        }
    )


class Gateway:
    backend_name = "legacy"

    def __init__(self, *, timeout=False, mutate=False, fail_read=False):
        from zentao_cli.domain import BackendCapabilities, IdentitySummary

        self.capabilities = BackendCapabilities(bug_workflow=True)
        self.identity = IdentitySummary(account="alice", display_name="Alice")
        self.before = detail([(1, "旧备注")])
        self.after = self.before
        self.writes = 0
        self.timeout = timeout
        self.mutate = mutate
        self.fail_read = fail_read

    async def me(self):
        return self.identity

    async def bug(self, bug_id):
        if self.writes and self.fail_read:
            raise httpx.ReadTimeout("read")
        return self.after

    async def comment_bug(self, bug_id, body, uid, images=()):
        self.writes += 1
        body = "".join(f"<p>{escape(line)}</p>" for line in body.split("\n"))
        body += "".join(f'<img src="{{{image}.png}}" />' for image in images)
        self.after = detail(
            [(1, "旧备注"), (2, body)], status="closed" if self.mutate else "resolved"
        )
        if self.timeout:
            raise httpx.ReadTimeout("sent")
        return {}


def workflow(tmp_path, gateway):
    from zentao_cli.modules.bugs.comments import CommentWorkflow
    from zentao_cli.platform.operations.store import OperationStore

    return CommentWorkflow(gateway, OperationStore(tmp_path, "test-server-account"))


async def test_plan_is_zero_write_and_apply_is_verified_and_reusable(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "中文 <tag> & 数据\n第二行", ())
    assert gateway.writes == 0
    result = await flow.apply(plan, confirm=7)
    assert result["verified"] and result["action_id"] == 2
    assert gateway.writes == 1
    result2 = await flow.apply(plan, confirm=7)
    assert result2["verified"]
    assert gateway.writes == 1


@pytest.mark.parametrize(
    "timeout,mutate,fail_read,expected",
    [
        (True, False, False, None),
        (False, True, False, "WRITE_VERIFICATION_FAILED"),
        (False, False, True, "WRITE_OUTCOME_UNKNOWN"),
    ],
)
async def test_write_outcomes_and_no_blind_retry(tmp_path, timeout, mutate, fail_read, expected):
    gateway = Gateway(timeout=timeout, mutate=mutate, fail_read=fail_read)
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "证据", ())
    if expected:
        with pytest.raises(CommandError) as raised:
            await flow.apply(plan, confirm=7)
        assert raised.value.code == expected
        with pytest.raises(CommandError):
            await flow.apply(plan, confirm=7)
    else:
        assert (await flow.apply(plan, confirm=7))["verified"]
    assert gateway.writes == 1


async def test_target_and_plan_input_change_rejected_before_write(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "正文", ())
    with pytest.raises(CommandError):
        await flow.apply(plan, confirm=8)
    assert gateway.writes == 0


async def test_unsupported_backend_cannot_write(tmp_path):
    gateway = Gateway()
    gateway.backend_name = "rest-v1"
    with pytest.raises(CommandError) as raised:
        await workflow(tmp_path, gateway).plan(7, "正文", ())
    assert raised.value.code == "CAPABILITY_UNAVAILABLE"


async def test_changed_attachment_rejected_before_upload(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path / "journal", gateway)
    image = tmp_path / "evidence.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"test")
    plan = await flow.plan(7, "证据", (image,))
    image.write_bytes(b"changed")
    with pytest.raises(CommandError) as raised:
        await flow.apply(plan, confirm=7)
    assert raised.value.code == "INPUT_CHANGED"
    assert gateway.writes == 0
