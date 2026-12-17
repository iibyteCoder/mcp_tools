"""Cross-platform atomic local-file commit helpers shared by every layer."""

from __future__ import annotations

import json
import os
import stat
import tempfile
import time
from pathlib import Path

from zentao_cli.domain import ConfigurationError
from zentao_cli.security import sanitize_external

REPLACE_RETRY_DELAYS = (0.05, 0.1, 0.2)


def is_link_or_junction(path: Path) -> bool:
    """Detect symlinks and Windows reparse points, including Python 3.11 junctions."""
    try:
        status = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(status.st_mode) or bool(
        getattr(status, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def replace_with_retry(source: Path, destination: Path) -> None:
    """Retry transient Windows sharing violations without hiding persistent failures."""
    for retry_delay in (*REPLACE_RETRY_DELAYS, None):
        try:
            source.replace(destination)
            return
        except PermissionError:
            if retry_delay is None:
                raise
            time.sleep(retry_delay)


def write_json_atomic(destination: Path, value: object, *, overwrite: bool = False) -> int:
    """Write one UTF-8 JSON document atomically and return its byte size.

    `object` is the honest input: the only operation is a sanitize-then-dump, so
    callers may pass models, dicts or any other JSON-shaped value.
    """

    target = destination.expanduser().resolve()
    if target.exists() and not overwrite:
        raise ConfigurationError(f"输出文件已存在：{target}；请显式传 --overwrite")
    target.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(sanitize_external(value), ensure_ascii=False, indent=2, default=str) + "\n"
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".part", dir=target.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if overwrite:
            replace_with_retry(temporary, target)
        else:
            # Publishing a same-directory hard link is atomic and fails if another
            # writer created the destination after our initial existence check.
            try:
                os.link(temporary, target)
            except FileExistsError as error:
                raise ConfigurationError(
                    f"输出文件已存在：{target}；请显式传 --overwrite"
                ) from error
    finally:
        temporary.unlink(missing_ok=True)
    return len(content.encode("utf-8"))


__all__ = ["is_link_or_junction", "replace_with_retry", "write_json_atomic"]
