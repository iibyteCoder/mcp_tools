import httpx
import pytest
from filelock import Timeout
from test_mutations import Gateway, workflow

from zentao_cli.domain import CommandError
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail


class ImageGateway(Gateway):
    def __init__(self, *, fail_upload=None, broken_link=False):
        super().__init__()
        self.images = {}
        self.upload_calls = 0
        self.fail_upload = fail_upload
        self.broken_link = broken_link

    async def upload_image(self, name, content, uid):
        self.upload_calls += 1
        if self.upload_calls == self.fail_upload:
            raise httpx.ReadTimeout("upload")
        self.images[100 + self.upload_calls] = content
        return {"id": 100 + self.upload_calls, "extension": "png"}

    async def comment_bug(self, bug_id, body, uid, images=()):
        await super().comment_bug(bug_id, body, uid, images)
        if self.broken_link:
            raw = dict(self.after.raw)
            raw["actions"] = {key: dict(value) for key, value in raw["actions"].items()}
            for i in images:
                raw["actions"]["2"]["comment"] = raw["actions"]["2"]["comment"].replace(
                    f'src="{{{i}.png}}"', f'src="%7B{i}.png%7D" alt="{{{i}.png}}"'
                )
            self.after = build_bug_detail(raw)
        return {}

    async def download_file(self, file_id, extension, destination):
        destination.write_bytes(self.images[file_id])


async def test_images_must_be_linked_and_downloaded_for_verification(tmp_path):
    gateway = ImageGateway()
    flow = workflow(tmp_path / "journal", gateway)
    paths = []
    for i in range(3):
        path = tmp_path / f"image{i}.png"
        path.write_bytes(b"\x89PNG\r\n\x1a\n" + bytes([i]))
        paths.append(path)
    plan = await flow.plan(7, "三张证据", tuple(paths))
    result = await flow.apply(plan, confirm=7)
    assert result["file_ids"] == [101, 102, 103]
    assert result["verified"]
    assert (await flow.verify(str(plan.operation_id)))["verified"]
    assert gateway.upload_calls == 3 and gateway.writes == 1


async def test_partial_upload_cannot_be_replayed(tmp_path):
    gateway = ImageGateway(fail_upload=2)
    flow = workflow(tmp_path / "journal", gateway)
    path = tmp_path / "image.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n123")
    plan = await flow.plan(7, "证据", (path, path))
    with pytest.raises(CommandError) as raised:
        await flow.apply(plan, confirm=7)
    assert raised.value.code == "WRITE_PARTIALLY_APPLIED"
    with pytest.raises(CommandError):
        await flow.apply(plan, confirm=7)
    assert gateway.upload_calls == 2 and gateway.writes == 0


async def test_unlinked_image_is_not_success(tmp_path):
    gateway = ImageGateway(broken_link=True)
    flow = workflow(tmp_path / "journal", gateway)
    path = tmp_path / "image.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\n123")
    plan = await flow.plan(7, "证据", (path,))
    with pytest.raises(CommandError) as raised:
        await flow.apply(plan, confirm=7)
    assert raised.value.code == "WRITE_VERIFICATION_FAILED"


async def test_old_matching_comment_cannot_verify_new_operation(tmp_path):
    class NoEffectGateway(Gateway):
        async def comment_bug(self, *args):
            self.writes += 1
            return {}

    gateway = NoEffectGateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "旧备注", ())
    with pytest.raises(CommandError):
        await flow.apply(plan, confirm=7)


async def test_modified_plan_for_same_operation_is_rejected(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "正文", ())
    with pytest.raises(CommandError) as raised:
        await flow.apply(plan.model_copy(update={"body": "其他正文"}), confirm=7)
    assert raised.value.code == "INPUT_CHANGED"
    assert gateway.writes == 0


async def test_sending_record_after_crash_only_verifies(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "正文", ())
    record = flow.store.read(str(plan.operation_id))
    assert record is not None
    record["state"] = "sending"
    record["steps"]["submit"] = {"state": "sending"}
    flow.store.save(record)
    with pytest.raises(CommandError):
        await flow.apply(plan, confirm=7)
    assert gateway.writes == 0


async def test_operation_lock_prevents_competing_process(tmp_path):
    gateway = Gateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "正文", ())
    with flow.store.lock(str(plan.operation_id)), pytest.raises(Timeout):
        await workflow(tmp_path, gateway).apply(plan, confirm=7)
    assert gateway.writes == 0


async def test_edit_own_comment_uses_existing_action_and_rejects_stale_content(tmp_path):
    from test_mutations import detail

    class EditGateway(Gateway):
        async def edit_comment(self, action_id, body, uid, images=()):
            assert action_id == 1
            self.writes += 1
            self.after = detail([(1, body)])
            return {}

    gateway = EditGateway()
    flow = workflow(tmp_path, gateway)
    plan = await flow.plan(7, "修正说明", (), edit_action=1)
    result = await flow.apply(plan, confirm=7)
    assert result["action_id"] == 1 and gateway.writes == 1
    plan2 = await flow.plan(7, "修正说明2", (), edit_action=1)
    gateway.after = detail([(1, "另一处更改")])
    with pytest.raises(CommandError) as raised:
        await flow.apply(plan2, confirm=7)
    assert raised.value.code == "PLAN_STALE"
    assert gateway.writes == 1


async def test_edit_does_not_allow_other_authors_comment(tmp_path):
    gateway = Gateway()
    gateway.identity = gateway.identity.model_copy(update={"account": "bob"})
    with pytest.raises(CommandError):
        await workflow(tmp_path, gateway).plan(7, "修改", (), edit_action=1)
