"""Run one application operation and render one canonical result."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

import click

from zentao_cli.application import ZentaoApplication
from zentao_cli.composition import ApplicationRuntime
from zentao_cli.domain import CommandResult

from .context import AppContext
from .errors import map_error
from .output import emit_result

T = TypeVar("T")


def _absent_backend() -> str | None:
    return None


def _run_and_emit(
    context: AppContext,
    command: str,
    operation: Callable[[], T],
    backend: Callable[[], str | None] = _absent_backend,
) -> None:
    """The one tail every command shares: run, emit, map the failure, exit."""
    try:
        data = operation()
        emit_result(
            CommandResult.success(
                command,
                data,
                profile=context.profile.name,
                backend=backend(),
            ),
            json_mode=context.json_mode,
        )
    except Exception as error:
        mapped = map_error(error)
        emit_result(
            CommandResult.failure(
                command,
                mapped,
                profile=context.profile.name,
                backend=backend(),
            ),
            json_mode=context.json_mode,
        )
        raise click.exceptions.Exit(mapped.exit_code) from error


def execute(
    context: AppContext,
    command: str,
    operation: Callable[[ZentaoApplication], Awaitable[T]],
) -> None:
    captured: dict[str, str | None] = {"backend": None}

    def backend() -> str | None:
        return captured["backend"]

    def run() -> T:
        async def connect_and_run() -> T:
            async with ApplicationRuntime(
                context.profile, concurrency=context.concurrency
            ) as application:
                captured["backend"] = application.backend_name
                return await operation(application)

        return asyncio.run(connect_and_run())

    _run_and_emit(context, command, run, backend)


def execute_local(
    context: AppContext,
    command: str,
    operation: Callable[[], T],
) -> None:
    _run_and_emit(context, command, operation)


def execute_async(
    context: AppContext,
    command: str,
    operation: Callable[[], Awaitable[T]],
) -> None:
    """Direct async command with no application runtime (diagnostics, probes)."""

    async def run() -> T:
        return await operation()

    _run_and_emit(context, command, lambda: asyncio.run(run()))


__all__ = ["execute", "execute_async", "execute_local"]
