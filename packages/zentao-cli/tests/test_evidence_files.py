"""W5: boundary contract of the one PNG evidence rule implementation."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.modules.bugs.constants import (
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
    PNG_SIGNATURE,
)
from zentao_cli.modules.bugs.enums import BugCreateError
from zentao_cli.modules.bugs.evidence_files import (
    CHANGED_EVIDENCE_CONTENT_TEXT,
    CHANGED_EVIDENCE_FILE_TEXT,
    MAX_EVIDENCE_MIB,
    NOT_PNG_EVIDENCE_TEXT,
    TOO_LARGE_EVIDENCE_TEXT,
    TOO_MANY_EVIDENCE_TEXT,
    freeze_evidence,
    recheck_evidence,
)

PNG = PNG_SIGNATURE + b"0" * 24


def png_file(directory: Path, name: str, content: bytes = PNG) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    path.write_bytes(content)
    return path


def test_user_visible_limits_are_derived_from_the_frozen_constants() -> None:
    assert (MAX_EVIDENCE_FILES, MAX_EVIDENCE_BYTES) == (10, 10485760)
    assert MAX_EVIDENCE_MIB == 10
    count_text = f"最多支持 {MAX_EVIDENCE_FILES} 张 PNG 图片"
    size_text = f"证据文件不存在或超过 {MAX_EVIDENCE_MIB} MiB"
    assert count_text == TOO_MANY_EVIDENCE_TEXT
    assert size_text == TOO_LARGE_EVIDENCE_TEXT


def test_the_maximum_number_of_files_is_still_accepted(tmp_path: Path) -> None:
    images = tuple(
        png_file(tmp_path / "img", f"{index}.png") for index in range(MAX_EVIDENCE_FILES)
    )

    frozen = freeze_evidence(images, code=ErrorCode.INVALID_EVIDENCE)

    assert len(frozen) == MAX_EVIDENCE_FILES


def test_more_than_the_file_limit_is_rejected_with_the_comment_code(tmp_path: Path) -> None:
    images = tuple(
        png_file(tmp_path / "img", f"{index}.png") for index in range(MAX_EVIDENCE_FILES + 1)
    )

    with pytest.raises(CommandError) as error:
        freeze_evidence(images, code=ErrorCode.INVALID_EVIDENCE)

    assert error.value.code == "INVALID_EVIDENCE"
    assert error.value.message == TOO_MANY_EVIDENCE_TEXT
    assert error.value.details == {"count": MAX_EVIDENCE_FILES + 1, "max": MAX_EVIDENCE_FILES}


def test_the_creation_contract_keeps_its_own_error_code(tmp_path: Path) -> None:
    images = tuple(
        png_file(tmp_path / "img", f"{index}.png") for index in range(MAX_EVIDENCE_FILES + 1)
    )

    with pytest.raises(CommandError) as error:
        freeze_evidence(images, code=BugCreateError.INVALID_DRAFT)

    assert error.value.code == "INVALID_BUG_DRAFT"
    assert error.value.message == TOO_MANY_EVIDENCE_TEXT


def test_the_maximum_file_size_is_still_accepted(tmp_path: Path) -> None:
    image = png_file(tmp_path / "img", "at-limit.png", PNG + b"0" * (MAX_EVIDENCE_BYTES - len(PNG)))

    frozen = freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)

    assert frozen[0].size == MAX_EVIDENCE_BYTES


def test_a_file_over_the_size_limit_is_rejected(tmp_path: Path) -> None:
    over = MAX_EVIDENCE_BYTES - len(PNG) + 1
    image = png_file(tmp_path / "img", "over-limit.png", PNG + b"0" * over)

    with pytest.raises(CommandError) as error:
        freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)

    assert error.value.code == "INVALID_EVIDENCE"
    assert error.value.message == TOO_LARGE_EVIDENCE_TEXT
    assert error.value.details == {"path": str(image.resolve())}


def test_non_png_magic_is_rejected(tmp_path: Path) -> None:
    jpeg = tmp_path / "proof.png"
    jpeg.write_bytes(b"\xff\xd8\xff" + b"0" * 16)

    with pytest.raises(CommandError) as error:
        freeze_evidence((jpeg,), code=ErrorCode.INVALID_EVIDENCE)

    assert error.value.code == "INVALID_EVIDENCE"
    assert error.value.message == NOT_PNG_EVIDENCE_TEXT


def test_png_bytes_with_a_foreign_extension_are_rejected(tmp_path: Path) -> None:
    renamed = png_file(tmp_path, "proof.jpg")

    with pytest.raises(CommandError) as error:
        freeze_evidence((renamed,), code=ErrorCode.INVALID_EVIDENCE)

    assert error.value.code == "INVALID_EVIDENCE"
    assert error.value.message == NOT_PNG_EVIDENCE_TEXT


def test_unchanged_evidence_is_returned_as_the_upload_bytes(tmp_path: Path) -> None:
    image = png_file(tmp_path, "one.png")
    frozen = freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)

    pending = recheck_evidence(frozen)

    assert frozen[0].sha256 == hashlib.sha256(PNG).hexdigest()
    assert pending == (("one.png", PNG),)


def test_content_change_after_plan_is_rejected(tmp_path: Path) -> None:
    image = png_file(tmp_path, "one.png")
    frozen = freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)
    # Same length, different bytes: only the frozen fingerprint can catch it.
    image.write_bytes(PNG[:-1] + b"1")

    with pytest.raises(CommandError) as error:
        recheck_evidence(frozen)

    assert error.value.code == "INPUT_CHANGED"
    assert error.value.message == CHANGED_EVIDENCE_CONTENT_TEXT


def test_size_change_after_plan_is_rejected(tmp_path: Path) -> None:
    image = png_file(tmp_path, "one.png")
    frozen = freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)
    image.write_bytes(PNG + b"x")

    with pytest.raises(CommandError) as error:
        recheck_evidence(frozen)

    assert error.value.code == "INPUT_CHANGED"
    assert error.value.message == CHANGED_EVIDENCE_FILE_TEXT


def test_deleted_file_after_plan_is_rejected(tmp_path: Path) -> None:
    image = png_file(tmp_path, "one.png")
    frozen = freeze_evidence((image,), code=ErrorCode.INVALID_EVIDENCE)
    image.unlink()

    with pytest.raises(CommandError) as error:
        recheck_evidence(frozen)

    assert error.value.code == "INPUT_CHANGED"
    assert error.value.message == CHANGED_EVIDENCE_FILE_TEXT
