"""Connection, identity, authentication, and doctor commands."""

from __future__ import annotations

import asyncio
import getpass
import sys
from collections.abc import Awaitable, Callable
from typing import TypeVar

import click

from zentao_cli.adapters.authentication import (
    clear_authentication,
    store_authentication,
)
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.probe import probe
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.application.diagnostics import (
    AuthenticationCheck,
    AuthenticationReport,
    ServerReport,
    StoredCredential,
)
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.composition import diagnose
from zentao_cli.domain import BackendCapabilities, BackendName, CommandResult
from zentao_cli.domain.json import JsonObject

from .context import AppContext
from .errors import map_error
from .execution import execute, execute_local
from .output import emit_result

T = TypeVar("T")


def register_access(root: click.Group, org: click.Group) -> None:
    @root.command("doctor")
    @click.pass_obj
    def doctor(context: AppContext) -> None:
        """Check configuration, credentials, server, identity, and capabilities."""

        async def operation() -> JsonObject:
            report = await diagnose(context.profile, concurrency=context.concurrency)
            return report.serialized()

        _execute_direct(context, "system.doctor", operation)

    @root.group("auth")
    def auth_group() -> None:
        """Manage credentials and verify authentication."""

    @auth_group.command("store")
    @click.option("--password-stdin", is_flag=True)
    @click.pass_obj
    def auth_store(context: AppContext, password_stdin: bool) -> None:
        password = _read_password(password_stdin)
        try:
            execute_local(
                context,
                "system.auth.store",
                lambda: _store(context, password),
            )
        finally:
            password = ""

    @auth_group.command("check")
    @click.pass_obj
    def auth_check(context: AppContext) -> None:
        async def operation(application: ZentaoApplication) -> AuthenticationReport:
            return AuthenticationReport(
                authenticated=True,
                authentication=AuthenticationCheck.model_validate(
                    application.authentication.model_dump()
                ),
                backend=application.backend_name,
                account=context.profile.account,
            )

        execute(context, "system.auth.check", operation)

    @auth_group.command("clear")
    @click.pass_obj
    def auth_clear(context: AppContext) -> None:
        execute_local(
            context,
            "system.auth.clear",
            lambda: clear_authentication(context.profile),
        )

    @root.group("server")
    def server_group() -> None:
        """Probe server capabilities without authentication."""

    @server_group.command("probe")
    @click.pass_obj
    def server_probe(context: AppContext) -> None:
        async def operation() -> ServerReport:
            result = await probe(context.profile)
            return ServerReport(
                base_url=result.base_url,
                backend=result.backend,
                reachable=result.reachable,
                version=result.version,
                detail=result.detail,
                capabilities=_capabilities(result.backend),
            )

        _execute_direct(context, "system.server.probe", operation)

    @org.group("user")
    def user_group() -> None:
        """Read authenticated identity."""

    @user_group.command("me")
    @click.pass_obj
    def user_me(context: AppContext) -> None:
        execute(context, "org.user.me", lambda application: application.identity())


def _capabilities(backend: str) -> BackendCapabilities:
    if backend == BackendName.LEGACY:
        return LegacySessionBackend.capabilities
    if backend == BackendName.REST_V1:
        return RestV1Backend.capabilities
    return BackendCapabilities()


def _read_password(password_stdin: bool) -> str:
    if not password_stdin:
        return getpass.getpass("Password: ")
    if sys.stdin.isatty():
        return getpass.getpass("Password: ")
    return sys.stdin.readline().rstrip("\r\n")


def _success(context: AppContext, command: str, data: object) -> None:
    emit_result(
        CommandResult.success(command, data, profile=context.profile.name),
        json_mode=context.json_mode,
    )


def _store(context: AppContext, password: str) -> StoredCredential:
    store_authentication(context.profile, password)
    return StoredCredential(stored=True, profile=context.profile.name)


def _execute_direct(
    context: AppContext, command: str, operation: Callable[[], Awaitable[T]]
) -> None:
    async def run() -> T:
        return await operation()

    try:
        data = asyncio.run(run())
        _success(context, command, data)
    except Exception as error:
        mapped = map_error(error)
        emit_result(
            CommandResult.failure(command, mapped, profile=context.profile.name),
            json_mode=context.json_mode,
        )
        raise click.exceptions.Exit(mapped.exit_code) from error


__all__ = ["register_access"]
