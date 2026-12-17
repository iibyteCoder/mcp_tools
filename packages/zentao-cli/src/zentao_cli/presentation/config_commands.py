"""Configuration command adapter."""

from __future__ import annotations

import click

from zentao_cli.adapters.config import (
    config_path,
    list_profiles,
    resolve_credential,
    save_profile,
)
from zentao_cli.domain import BackendName, Profile
from zentao_cli.domain.json import JsonObject
from zentao_cli.domain.limits import DEFAULT_TIMEOUT, TIMEOUT_MIN

from .context import AppContext
from .execution import execute_local


def register_config(root: click.Group) -> None:
    @root.group("profile")
    def config_group() -> None:
        """Manage connection profiles without storing passwords."""

    @config_group.command("list")
    @click.pass_obj
    def config_list(context: AppContext) -> None:
        """List configured profile names."""
        execute_local(context, "system.profile.list", lambda: {"profiles": list_profiles()})

    @config_group.command("show")
    @click.pass_obj
    def config_show(context: AppContext) -> None:
        """Show the effective profile without secrets."""
        credential = resolve_credential(context.profile, required=False)
        data = {
            "profile": context.profile.name,
            "base_url": context.profile.base_url,
            "account": context.profile.account,
            "backend": context.profile.backend,
            "timeout": context.profile.timeout,
            "verify_tls": context.profile.verify_tls,
            "config_path": str(config_path()),
            "credential_source": credential.source.value,
            "credential_available": credential.available,
        }
        execute_local(context, "system.profile.show", lambda: data)

    @config_group.command("path")
    @click.pass_obj
    def config_path_command(context: AppContext) -> None:
        """Show the configuration file path."""
        execute_local(context, "system.profile.path", lambda: {"config_path": str(config_path())})

    @config_group.command("set")
    @click.option("--name", default="default", show_default=True)
    @click.option("--base-url", required=True)
    @click.option("--account", required=True)
    @click.option(
        "--backend",
        type=click.Choice([name.value for name in BackendName]),
        default=BackendName.AUTO,
    )
    @click.option("--timeout", type=click.FloatRange(min=TIMEOUT_MIN), default=DEFAULT_TIMEOUT)
    @click.option("--verify-tls/--no-verify-tls", default=True)
    @click.option("--default", "make_default", is_flag=True)
    @click.pass_obj
    def config_set(
        context: AppContext,
        name: str,
        base_url: str,
        account: str,
        backend: str,
        timeout: float,
        verify_tls: bool,
        make_default: bool,
    ) -> None:
        """Create or replace a profile."""

        def operation() -> JsonObject:
            profile = Profile(
                name=name,
                base_url=base_url,
                account=account,
                backend=BackendName(backend),
                timeout=timeout,
                verify_tls=verify_tls,
            )
            path = save_profile(profile, make_default=make_default)
            return {"saved": str(path), "profile": name}

        execute_local(context, "system.profile.set", operation)


__all__ = ["register_config"]


def render_profiles(data: object) -> None:
    profiles = data.get("profiles", []) if isinstance(data, dict) else []
    if not profiles:
        click.echo("No profiles configured.")
        return
    for profile in profiles:
        click.echo(str(profile))
