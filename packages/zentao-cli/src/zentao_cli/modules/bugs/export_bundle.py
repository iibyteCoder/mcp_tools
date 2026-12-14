"""Ownership-aware merging of CLI observations and local Bug workflow assets."""

from __future__ import annotations

import shutil
from pathlib import Path

from zentao_cli.adapters.files import is_link_or_junction
from zentao_cli.domain import ExportError
from zentao_cli.modules.bugs.enums import BugExportDocument
from zentao_cli.modules.bugs.evidence_models import BugExportManifest


def _read_manifest(root: Path) -> BugExportManifest:
    path = root / BugExportDocument.MANIFEST
    try:
        manifest = BugExportManifest.model_validate_json(path.read_text(encoding="utf-8"))
        if str(manifest.bug_id) != root.name:
            raise ValueError("manifest bug identity")
        return manifest
    except (OSError, ValueError) as error:
        raise ExportError(f"旧导出清单无法安全识别，未刷新：{path}") from error


def _merge_assets(source: Path, destination: Path, root: Path, owned: set[str]) -> None:
    """Copy only missing assets; collisions require explicit file ownership."""
    if is_link_or_junction(source):
        raise ExportError(f"导出目录含链接，请先核对归属：{source}")
    if source.is_dir():
        if destination.exists() and not destination.is_dir():
            raise ExportError(f"文件与本地目录冲突，未刷新：{source}")
        destination.mkdir(parents=True, exist_ok=True)
        for child in source.iterdir():
            _merge_assets(child, destination / child.name, root, owned)
    elif not source.is_file():
        raise ExportError(f"不支持的导出资产：{source}")
    elif destination.exists():
        if source.relative_to(root).as_posix() not in owned or not destination.is_file():
            raise ExportError(f"CLI 文件与本地资产冲突，未刷新：{source}")
    else:
        shutil.copy2(source, destination, follow_symlinks=False)


def merge_export_bundle(previous_root: Path, stage: Path) -> None:
    """Preserve every non-CLI asset and retain attachments absent from this download."""
    previous = (
        _read_manifest(previous_root)
        if (previous_root / BugExportDocument.MANIFEST).exists()
        else None
    )
    owned = {item.value for item in BugExportDocument}
    if previous is not None:
        owned.update(item.path for item in previous.attachments)
    if previous_root.exists():
        _merge_assets(previous_root, stage, previous_root, owned)

    manifest_path = stage / BugExportDocument.MANIFEST
    current = BugExportManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    downloaded = {item.path for item in current.attachments}
    previous_attachments = previous.attachments if previous is not None else ()
    retained = tuple(
        item.model_copy(update={"retained": True, "size": (stage / item.path).stat().st_size})
        for item in previous_attachments
        if item.path not in downloaded and (stage / item.path).is_file()
    )
    merged = current.model_copy(update={"attachments": (*current.attachments, *retained)})
    manifest_path.write_text(merged.model_dump_json(by_alias=True, indent=2), encoding="utf-8")
