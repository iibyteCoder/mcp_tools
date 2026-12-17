"""Connection, identity, authentication, and doctor commands."""

from __future__ import annotations

import getpass
import sys

import click

from zentao_cli.application.access import authentication_report
from zentao_cli.application.diagnostics import AuthenticationReport, ServerReport, StoredCredential
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.composition import access_service
from zentao_cli.domain.json import JsonObject

from .context import AppContext
from .execution import execute, execute_async, execute_local


def register_access(root: click.Group, org: click.Group) -> None:
    @root.command("doctor")
    @click.pass_obj
    def doctor(context: AppContext) -> None:
        """Check configuration, credentials, server, identity, and capabilities."""

        async def operation() -> JsonObject:
            report = await access_service().diagnose(
                context.profile, concurrency=context.concurrency
            )
            return report.serialized()

        execute_async(context, "system.doctor", operation)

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
            return authentication_report(application, account=context.profile.account)

        execute(context, "system.auth.check", operation)

    @auth_group.command("clear")
    @click.pass_obj
    def auth_clear(context: AppContext) -> None:
        execute_local(
            context,
            "system.auth.clear",
            lambda: access_service().clear_credentials(context.profile),
        )

    @root.group("server")
    def server_group() -> None:
        """Probe server capabilities without authentication."""

    @server_group.command("probe")
    @click.pass_obj
    def server_probe(context: AppContext) -> None:
        async def operation() -> ServerReport:
            return await access_service().probe(context.profile)

        execute_async(context, "system.server.probe", operation)

    @org.group("user")
    def user_group() -> None:
        """Read authenticated identity."""

    @user_group.command("me")
    @click.pass_obj
    def user_me(context: AppContext) -> None:
        execute(context, "org.user.me", lambda application: application.identity())


def _read_password(password_stdin: bool) -> str:
    if not password_stdin:
        return getpass.getpass("Password: ")
    if sys.stdin.isatty():
        return getpass.getpass("Password: ")
    return sys.stdin.readline().rstrip("\r\n")


def _store(context: AppContext, password: str) -> StoredCredential:
    return access_service().store_credential(context.profile, password)


__all__ = ["register_access"]
