"""Local-only export refresh and recovery contract; never contacts ZenTao."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import pytest

from zentao_cli.domain import DownloadResult, ExportError, Profile
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.evidence import export_bug


class Gateway:
    profile_config = Profile(base_url="http://zentao.test", account="tester", backend="legacy")
    concurrency = 2
    backend_name = "legacy"

    async def bug(self, bug_id):
        return build_bug_detail(
            {
                "bug": {
                    "id": bug_id,
                    "title": "fresh title",
                    "status": "active",
                    "files": {"10": {"id": "10", "extension": "png", "title": "screen"}},
                }
            }
        )

    async def download_file(self, file_id, extension, destination):
        destination.write_bytes(b"fresh attachment")
        return DownloadResult(path=destination, size=16, content_type="image/png")


class FailingGateway(Gateway):
    async def download_file(self, file_id, extension, destination):
        destination.write_bytes(b"partial")
        raise OSError("download failed")


class EditingGateway(Gateway):
    def __init__(self, target, change):
        self.target, self.change = target, change

    async def download_file(self, file_id, extension, destination):
        if self.change == "new":
            (self.target / "new-proof").write_bytes(b"new")
        elif self.change == "edit":
            (self.target / "fact").write_bytes(b"edited")
        else:
            (self.target / "fact").unlink()
        return await super().download_file(file_id, extension, destination)


class BlockingGateway(Gateway):
    def __init__(self):
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def download_file(self, file_id, extension, destination):
        destination.write_bytes(b"partial")
        self.started.set()
        await self.release.wait()
        return await super().download_file(file_id, extension, destination)


@pytest.mark.parametrize("attachments", [False, True])
async def test_refresh_preserves_all_local_assets(tmp_path, attachments):
    gateway = Gateway()
    await export_bug(gateway, 2, tmp_path)
    target = tmp_path / "2"
    assets = {
        "current-fact.md": b"facts",
        "resolve-actual-fix-plan.json": b'{"frozen": true}',
        "evidence/deep/related-fix.md": b"evidence",
        "unknown/nested/value.bin": bytes(range(256)),
        "attachments/local-proof.png": b"proof",
    }
    for name, content in assets.items():
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    (target / "empty-evidence").mkdir()
    (target / "README.md").write_text("stale", encoding="utf-8")
    (target / "attachments/10.png").write_bytes(b"old attachment")
    result = await export_bug(
        gateway, 2, tmp_path, overwrite=True, download_attachments=attachments
    )
    for name, content in assets.items():
        assert (target / name).read_bytes() == content
    assert (target / "empty-evidence").is_dir()
    assert "fresh title" in (target / "README.md").read_text(encoding="utf-8")
    assert (target / "attachments/10.png").read_bytes() == (
        b"fresh attachment" if attachments else b"old attachment"
    )
    assert result.attachments == int(attachments)
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["attachments"][0]["path"] == "attachments/10.png"


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("occupied", ["file", "nonempty", "empty", "absent"])
async def test_initial_export_target_contract(tmp_path, occupied):
    target = tmp_path / "2"
    if occupied == "file":
        target.write_bytes(b"mine")
    elif occupied != "absent":
        target.mkdir()
        if occupied == "nonempty":
            (target / "mine").write_bytes(b"mine")
    if occupied in {"file", "nonempty"}:
        with pytest.raises(ExportError):
            await export_bug(Gateway(), 2, tmp_path)
        assert (target if occupied == "file" else target / "mine").read_bytes() == b"mine"
    else:
        await export_bug(Gateway(), 2, tmp_path)
        assert (target / "README.md").is_file()


@pytest.mark.parametrize("collision", ["attachment", "document-directory", "attachment-directory"])
async def test_unowned_and_type_conflicts_leave_target_unchanged(tmp_path, collision):
    target = tmp_path / "2"
    target.mkdir()
    path = (
        target
        / {
            "attachment": "attachments/10.png",
            "document-directory": "README.md/nested/proof",
            "attachment-directory": "attachments/proof",
        }[collision]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"mine")
    if collision == "attachment-directory":
        path.unlink()
        path.parent.rmdir()
        (target / "attachments").write_bytes(b"mine")
    before = tree(target)
    with pytest.raises((ExportError, OSError)):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(target) == before
    assert not list(tmp_path.glob("*.backup"))


async def test_none_preserves_untracked_attachment_at_download_path(tmp_path):
    target = tmp_path / "2/attachments"
    target.mkdir(parents=True)
    (target / "10.png").write_bytes(b"local proof")
    await export_bug(Gateway(), 2, tmp_path, overwrite=True, download_attachments=False)
    assert (target / "10.png").read_bytes() == b"local proof"


async def test_legacy_windows_manifest_is_retained(tmp_path):
    await export_bug(Gateway(), 2, tmp_path)
    path = tmp_path / "2/manifest.json"
    manifest = json.loads(path.read_text())
    manifest["attachments"][0]["path"] = "attachments\\10.png"
    path.write_text(json.dumps(manifest))
    await export_bug(Gateway(), 2, tmp_path, overwrite=True, download_attachments=False)
    assert json.loads(path.read_text())["attachments"][0]["retained"] is True


async def test_attachment_removed_from_server_is_still_retained(tmp_path):
    await export_bug(Gateway(), 2, tmp_path)
    gateway = Gateway()
    detail = await gateway.bug(2)

    async def without_attachments(bug_id):
        return detail.model_copy(update={"attachments": ()})

    gateway.bug = without_attachments
    result = await export_bug(gateway, 2, tmp_path, overwrite=True)
    assert result.attachments == 0
    assert (tmp_path / "2/attachments/10.png").read_bytes() == b"fresh attachment"
    manifest = json.loads((tmp_path / "2/manifest.json").read_text())
    assert manifest["attachments"][0]["retained"] is True


async def test_overwrite_refuses_file_target(tmp_path):
    (tmp_path / "2").write_bytes(b"local file")
    with pytest.raises(ExportError):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert (tmp_path / "2").read_bytes() == b"local file"


async def test_nested_link_is_rejected_before_following_or_publishing(tmp_path, monkeypatch):
    await export_bug(Gateway(), 2, tmp_path)
    before = tree(tmp_path / "2")
    path = tmp_path / "2/attachments"
    monkeypatch.setattr(
        "zentao_cli.modules.bugs.export_bundle.is_link_or_junction",
        lambda candidate: candidate == path,
    )
    with pytest.raises(ExportError, match="链接"):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(tmp_path / "2") == before


@pytest.mark.parametrize("phase", ["render", "copy", "backup"])
async def test_precommit_failure_keeps_original_bundle(tmp_path, monkeypatch, phase):
    await export_bug(Gateway(), 2, tmp_path)
    (tmp_path / "2/fact").write_bytes(b"proof")
    before = tree(tmp_path / "2")

    def fail(*args, **kwargs):
        raise OSError("injected precommit failure")

    if phase == "render":
        monkeypatch.setattr("zentao_cli.modules.bugs.evidence._write_text", fail)
    elif phase == "copy":
        monkeypatch.setattr("zentao_cli.modules.bugs.export_bundle.shutil.copy2", fail)
    else:
        original = Path.replace

        def fail_backup(source, destination):
            if Path(destination).name.endswith(".backup"):
                fail()
            return original(source, destination)

        monkeypatch.setattr(Path, "replace", fail_backup)
    with pytest.raises(OSError):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(tmp_path / "2") == before
    assert not list(tmp_path.glob("*.part"))


async def test_download_cancellation_preserves_original(tmp_path):
    await export_bug(Gateway(), 2, tmp_path)
    before = tree(tmp_path / "2")
    gateway = BlockingGateway()
    task = asyncio.create_task(export_bug(gateway, 2, tmp_path, overwrite=True))
    await asyncio.wait_for(gateway.started.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert tree(tmp_path / "2") == before
    assert not list(tmp_path.glob("*.part"))
    await export_bug(Gateway(), 2, tmp_path, overwrite=True)


@pytest.mark.parametrize(
    "invalid",
    [
        "bad json",
        '{"schema":"unknown"}',
        '{"schema":"zentao-bug-export/v7","bug_id":2,"attachments":[{"path":"../proof"}]}',
    ],
)
async def test_invalid_manifest_fails_closed(tmp_path, invalid):
    target = tmp_path / "2"
    target.mkdir()
    (target / "manifest.json").write_text(invalid)
    before = tree(target)
    with pytest.raises(ExportError):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(target) == before


async def test_failed_partial_attachment_keeps_previous_bytes(tmp_path):
    await export_bug(Gateway(), 2, tmp_path)
    result = await export_bug(FailingGateway(), 2, tmp_path, overwrite=True)
    assert len(result.failed_attachments) == 1
    assert (tmp_path / "2/attachments/10.png").read_bytes() == b"fresh attachment"
    assert not list((tmp_path / "2").rglob("*.download"))


@pytest.mark.parametrize("failure", [OSError, KeyboardInterrupt, asyncio.CancelledError])
async def test_publish_failure_rolls_back(tmp_path, monkeypatch, failure):
    await export_bug(Gateway(), 2, tmp_path)
    before = tree(tmp_path / "2")
    original = Path.replace

    def fail(source, destination):
        if source.name.endswith(".part") and Path(destination).name == "2":
            raise failure("publish failed")
        return original(source, destination)

    monkeypatch.setattr(Path, "replace", fail)
    with pytest.raises(failure):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(tmp_path / "2") == before
    assert not list(tmp_path.glob("*.backup"))


async def test_failed_rollback_keeps_backup_and_prevents_further_refresh(tmp_path, monkeypatch):
    await export_bug(Gateway(), 2, tmp_path)
    (tmp_path / "2/fact").write_bytes(b"proof")
    before = tree(tmp_path / "2")
    original = Path.replace

    def fail(source, destination):
        if Path(destination) == tmp_path / "2" and source.name.endswith((".part", ".backup")):
            raise OSError("publish and restore unavailable")
        return original(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", fail)
        with pytest.raises(OSError):
            await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert not (tmp_path / "2").exists()
    backup = next(tmp_path.glob(".2.*.backup"))
    assert tree(backup) == before
    with pytest.raises(ExportError, match="未完成导出"):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(backup) == before
    backup.replace(tmp_path / "2")
    await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert (tmp_path / "2/fact").read_bytes() == b"proof"


async def test_new_target_during_publication_keeps_both_directories(tmp_path, monkeypatch):
    await export_bug(Gateway(), 2, tmp_path)
    (tmp_path / "2/fact").write_bytes(b"old")
    original = Path.replace

    def concurrent_change(source, destination):
        result = original(source, destination)
        if Path(destination).name.endswith(".backup"):
            (tmp_path / "2").mkdir()
            (tmp_path / "2/new-proof").write_bytes(b"new")
        return result

    monkeypatch.setattr(Path, "replace", concurrent_change)
    with pytest.raises(ExportError):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert (tmp_path / "2/new-proof").read_bytes() == b"new"
    backup = next(tmp_path.glob(".2.*.backup"))
    assert (backup / "fact").read_bytes() == b"old"


@pytest.mark.parametrize("change", ["new", "edit", "delete"])
async def test_edits_during_download_are_preserved(tmp_path, change):
    await export_bug(Gateway(), 2, tmp_path)
    target = tmp_path / "2"
    (target / "fact").write_bytes(b"old")
    await export_bug(EditingGateway(target, change), 2, tmp_path, overwrite=True)
    assert (target / "README.md").is_file()
    if change == "new":
        assert (target / "new-proof").read_bytes() == b"new"
    elif change == "edit":
        assert (target / "fact").read_bytes() == b"edited"
    else:
        assert not (target / "fact").exists()


@pytest.mark.parametrize("published", [False, True])
async def test_hard_process_exit_keeps_backup_and_prevents_further_refresh(tmp_path, published):
    await export_bug(Gateway(), 2, tmp_path)
    (tmp_path / "2/fact").write_bytes(b"proof")
    before = tree(tmp_path / "2")
    script = """
import os, sys
from pathlib import Path
from zentao_cli.modules.bugs.export_transaction import ExportTransaction
root = Path(sys.argv[1])
with ExportTransaction(root, 2, overwrite=True) as tx:
    tx.target.replace(tx.backup)
    if sys.argv[2] == "True":
        tx.stage.mkdir(exist_ok=True)
        (tx.stage / "new").write_text("new generation")
        tx.stage.replace(tx.target)
    os._exit(73)
"""
    result = subprocess.run([sys.executable, "-c", script, str(tmp_path), str(published)])
    assert result.returncode == 73
    backup = next(tmp_path.glob(".2.*.backup"))
    assert tree(backup) == before
    with pytest.raises(ExportError, match="未完成导出"):
        await export_bug(Gateway(), 2, tmp_path, overwrite=True)
    assert tree(backup) == before
    if published:
        assert (tmp_path / "2/new").read_text() == "new generation"
    else:
        assert not (tmp_path / "2").exists()


async def test_none_then_all_refreshes_previously_managed_attachment(tmp_path):
    gateway = Gateway()
    await export_bug(gateway, 2, tmp_path)
    await export_bug(gateway, 2, tmp_path, overwrite=True, download_attachments=False)
    result = await export_bug(gateway, 2, tmp_path, overwrite=True)
    assert result.attachments == 1
    assert (tmp_path / "2/attachments/10.png").read_bytes() == b"fresh attachment"
    manifest = json.loads((tmp_path / "2/manifest.json").read_text(encoding="utf-8"))
    assert manifest["attachments"][0]["retained"] is False
