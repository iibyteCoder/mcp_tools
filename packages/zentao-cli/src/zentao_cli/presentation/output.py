"""One output implementation for every presentation adapter."""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from typing import Any

import click

from zentao_cli.domain import CommandError, CommandResult
from zentao_cli.security import sanitize_external, sanitize_text

_renderers: dict[str, Callable[[Any], None]] = {}


def register_renderer(command: str, renderer: Callable[[Any], None]) -> None:
    """Register a resource renderer at composition time."""
    if command in _renderers:
        raise ValueError(f"Renderer already registered: {command}")
    _renderers[command] = renderer


def emit_result(result: CommandResult, *, json_mode: bool) -> None:
    if json_mode:
        rendered = json.dumps(
            sanitize_external(result),
            ensure_ascii=False,
            indent=2,
            default=str,
        )
        binary = getattr(sys.stdout, "buffer", None)
        if binary is not None:
            binary.write(f"{rendered}\n".encode())
            binary.flush()
        else:
            click.echo(rendered)
        return
    if not result.ok:
        assert result.error is not None
        click.echo(
            f"Error [{result.error.code}]: {sanitize_text(result.error.message)}",
            err=True,
        )
        return
    _emit_human(result.command, sanitize_external(result.data))


def emit_failure(
    command: str,
    error: CommandError,
    *,
    json_mode: bool,
    profile: str | None = None,
    backend: str | None = None,
) -> None:
    emit_result(
        CommandResult.failure(command, error, profile=profile, backend=backend),
        json_mode=json_mode,
    )


def _emit_human(command: str, data: Any) -> None:
    renderer = _renderers.get(command)
    if renderer is not None:
        renderer(data)
        return
    if isinstance(data, dict):
        for key, value in data.items():
            click.echo(f"{key}: {value}")
        return
    if isinstance(data, (list, tuple)):
        for item in data:
            click.echo(str(item))
        return
    if data is not None:
        click.echo(str(data))


__all__ = ["emit_failure", "emit_result", "register_renderer"]
