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


def execute(
    context: AppContext,
    command: str,
    operation: Callable[[ZentaoApplication], Awaitable[T]],
) -> None:
    backend: str | None = None

    async def run() -> T:
        nonlocal backend
        async with ApplicationRuntime(
            context.profile, concurrency=context.concurrency
        ) as application:
            backend = application.backend_name
            return await operation(application)

    try:
        data = asyncio.run(run())
        result = CommandResult.success(
            command,
            data,
            profile=context.profile.name,
            backend=backend,
        )
        emit_result(result, json_mode=context.json_mode)
    except Exception as error:
        mapped = map_error(error)
        emit_result(
            CommandResult.failure(
                command,
                mapped,
                profile=context.profile.name,
                backend=backend,
            ),
            json_mode=context.json_mode,
        )
        raise click.exceptions.Exit(mapped.exit_code) from error


def execute_local(
    context: AppContext,
    command: str,
    operation: Callable[[], T],
) -> None:
    try:
        data = operation()
        emit_result(
            CommandResult.success(command, data, profile=context.profile.name),
            json_mode=context.json_mode,
        )
    except Exception as error:
        mapped = map_error(error)
        emit_result(
            CommandResult.failure(command, mapped, profile=context.profile.name),
            json_mode=context.json_mode,
        )
        raise click.exceptions.Exit(mapped.exit_code) from error


__all__ = ["execute", "execute_local"]
