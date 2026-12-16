"""One implementation for freezing a plan to a local file and reporting it."""

from __future__ import annotations

from pathlib import Path

import click

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.domain.json import JsonObject

PLAN_OUTPUT_EXISTS = "计划输出文件已存在，请使用新路径"


def ensure_output_available(path: Path | None) -> None:
    """Reject an existing destination before any plan (and journal) is frozen."""
    if path is not None and path.exists():
        raise click.UsageError(PLAN_OUTPUT_EXISTS)


def write_plan(path: Path | None, plan: JsonObject) -> str | None:
    """Commit one frozen plan atomically and return the path it was written to."""
    if path is None:
        return None
    write_json_atomic(path, plan, overwrite=False)
    return str(path.expanduser().resolve())


def plan_response(plan: JsonObject, output: str | None) -> JsonObject:
    """Bug write commands answer with the frozen plan plus where it was saved."""
    return {"plan": plan, "output": output}


__all__ = [
    "PLAN_OUTPUT_EXISTS",
    "ensure_output_available",
    "plan_response",
    "write_plan",
]
