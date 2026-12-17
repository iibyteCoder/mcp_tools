"""The one implementation of the PNG evidence rules behind Bug writes.

Comments and Bug creation accept the same evidence: at most `MAX_EVIDENCE_FILES`
PNG files, each at most `MAX_EVIDENCE_BYTES`, identified by the SHA-256 of the
exact bytes a plan froze. `freeze_evidence` decides what may enter a plan and
`recheck_evidence` refuses to upload anything but the frozen bytes; neither
decides an error code, each caller passes the code its command contract already
publishes. User-visible wording is derived from the limits so it cannot drift.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Final

from zentao_cli.domain import CommandError
from zentao_cli.modules.bugs.constants import (
    EVIDENCE_EXTENSION,
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
    PNG_SIGNATURE,
)
from zentao_cli.modules.bugs.mutation_models import EvidenceFile
from zentao_cli.platform.operations.models import OperationError

MIB: Final = 1024 * 1024
MAX_EVIDENCE_MIB: Final = MAX_EVIDENCE_BYTES // MIB

TOO_MANY_EVIDENCE_TEXT: Final = f"最多支持 {MAX_EVIDENCE_FILES} 张 PNG 图片"
TOO_LARGE_EVIDENCE_TEXT: Final = f"证据文件不存在或超过 {MAX_EVIDENCE_MIB} MiB"
NOT_PNG_EVIDENCE_TEXT: Final = "当前仅支持 PNG 图片证据"
UPLOAD_SIZE_TEXT: Final = f"只支持不超过 {MAX_EVIDENCE_MIB} MiB 的 PNG 图片"
CHANGED_EVIDENCE_FILE_TEXT: Final = "计划中的图片文件已变化"
CHANGED_EVIDENCE_CONTENT_TEXT: Final = "计划中的图片内容已变化"


def freeze_evidence(paths: Iterable[Path], *, code: str) -> tuple[EvidenceFile, ...]:
    """Validate the evidence paths and fingerprint the bytes a plan will upload."""

    items = tuple(paths)
    if len(items) > MAX_EVIDENCE_FILES:
        raise CommandError(
            code,
            TOO_MANY_EVIDENCE_TEXT,
            details={"count": len(items), "max": MAX_EVIDENCE_FILES},
        )
    files: list[EvidenceFile] = []
    for path in items:
        resolved = path.expanduser().resolve()
        if not resolved.is_file() or not 0 < resolved.stat().st_size <= MAX_EVIDENCE_BYTES:
            raise CommandError(code, TOO_LARGE_EVIDENCE_TEXT, details={"path": str(resolved)})
        content = resolved.read_bytes()
        if resolved.suffix.lower() != f".{EVIDENCE_EXTENSION}" or not content.startswith(
            PNG_SIGNATURE
        ):
            raise CommandError(code, NOT_PNG_EVIDENCE_TEXT, details={"path": str(resolved)})
        files.append(
            EvidenceFile(
                path=str(resolved),
                name=resolved.name,
                size=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
            )
        )
    return tuple(files)


def recheck_evidence(evidence: Sequence[EvidenceFile]) -> tuple[tuple[str, bytes], ...]:
    """Return the frozen bytes for upload, or fail before any remote side effect."""

    pending: list[tuple[str, bytes]] = []
    for item in evidence:
        path = Path(item.path)
        if not path.is_file() or path.stat().st_size != item.size:
            raise CommandError(OperationError.INPUT_CHANGED, CHANGED_EVIDENCE_FILE_TEXT)
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != item.sha256:
            raise CommandError(OperationError.INPUT_CHANGED, CHANGED_EVIDENCE_CONTENT_TEXT)
        pending.append((item.name, content))
    return tuple(pending)


__all__ = [
    "CHANGED_EVIDENCE_CONTENT_TEXT",
    "CHANGED_EVIDENCE_FILE_TEXT",
    "MAX_EVIDENCE_MIB",
    "MIB",
    "NOT_PNG_EVIDENCE_TEXT",
    "TOO_LARGE_EVIDENCE_TEXT",
    "TOO_MANY_EVIDENCE_TEXT",
    "UPLOAD_SIZE_TEXT",
    "freeze_evidence",
    "recheck_evidence",
]
