"""Merge CLI-owned export files without discarding local workflow assets."""

from __future__ import annotations

import shutil
from pathlib import Path
from uuid import uuid4

from zentao_cli.adapters.files import is_link_or_junction, replace_with_retry
from zentao_cli.domain import ExportError
from zentao_cli.modules.bugs.enums import BugExportArtifactSuffix
from zentao_cli.modules.bugs.export_bundle import merge_export_bundle


class ExportTransaction:
    """Merge before publishing; restore the original directory if publication fails."""

    def __init__(self, output_root: Path, bug_id: int, *, overwrite: bool) -> None:
        self.output_root = output_root.expanduser().resolve()
        self.target = self.output_root / str(bug_id)
        transaction_name = f".{bug_id}.{uuid4().hex}"
        self.stage = self.output_root / f"{transaction_name}{BugExportArtifactSuffix.STAGING}"
        self.backup = self.output_root / f"{transaction_name}{BugExportArtifactSuffix.BACKUP}"
        self.overwrite = overwrite
        self.committed = False

    def __enter__(self) -> ExportTransaction:
        self.output_root.mkdir(parents=True, exist_ok=True)
        pending = next(
            self.output_root.glob(f".{self.target.name}.*{BugExportArtifactSuffix.BACKUP}"), None
        )
        if pending is not None:
            raise ExportError(f"存在未完成导出的备份，请先核对恢复：{pending}")
        if is_link_or_junction(self.target):
            raise ExportError(f"导出目标不能是链接：{self.target}")
        if self.target.exists():
            if not self.target.is_dir():
                raise ExportError(f"导出目标不是目录：{self.target}")
            if not self.overwrite and any(self.target.iterdir()):
                raise ExportError(f"导出目标已存在：{self.target}；如需覆盖请传 --overwrite")
        self.stage.mkdir()
        return self

    def commit(self) -> None:
        merge_export_bundle(self.target, self.stage)

        had_target = self.target.exists()
        if had_target:
            replace_with_retry(self.target, self.backup)
        try:
            if self.target.exists():
                raise ExportError(f"提交目标被其他写入占用，保留备份：{self.backup}")
            replace_with_retry(self.stage, self.target)
        except BaseException:
            if had_target and self.backup.exists() and not self.target.exists():
                replace_with_retry(self.backup, self.target)
            raise
        self.committed = True
        if self.backup.exists():
            shutil.rmtree(self.backup)

    def __exit__(self, *_: object) -> None:
        if not self.committed and self.stage.exists():
            shutil.rmtree(self.stage)
