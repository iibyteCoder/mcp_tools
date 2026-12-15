import os
import stat
from dataclasses import dataclass
from pathlib import Path

import pytest

from zentao_cli.adapters.files import is_link_or_junction, write_json_atomic
from zentao_cli.domain import ConfigurationError


@dataclass(frozen=True)
class WindowsFileStatus:
    """The Windows lstat attributes used by the cross-version link guard."""

    st_mode: int
    st_file_attributes: int


@pytest.mark.parametrize(
    "mode,attributes,expected",
    [
        (stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT, True),
        (stat.S_IFLNK, 0, True),
        (stat.S_IFREG, 0, False),
    ],
)
def test_link_guard_recognizes_windows_junctions_and_symlinks(
    tmp_path, monkeypatch, mode, attributes, expected
):
    status = WindowsFileStatus(mode, attributes)
    monkeypatch.setattr(Path, "lstat", lambda self: status)
    assert is_link_or_junction(tmp_path / "asset") is expected


def test_link_guard_accepts_ordinary_files_directories_and_missing_paths(tmp_path):
    path = tmp_path / "asset"
    assert is_link_or_junction(path) is False
    path.write_bytes(b"proof")
    assert is_link_or_junction(path) is False
    assert is_link_or_junction(tmp_path) is False


def test_no_overwrite_preserves_file_created_during_serialization(tmp_path, monkeypatch):
    from zentao_cli.adapters import files

    target = tmp_path / "daily.json"
    original_fsync = os.fsync

    def concurrent_writer(descriptor):
        original_fsync(descriptor)
        target.write_text("another report", encoding="utf-8")

    monkeypatch.setattr(files.os, "fsync", concurrent_writer)
    with pytest.raises(ConfigurationError):
        write_json_atomic(target, {"hours": "2"})
    assert target.read_text(encoding="utf-8") == "another report"
    assert not list(tmp_path.glob("*.part"))
