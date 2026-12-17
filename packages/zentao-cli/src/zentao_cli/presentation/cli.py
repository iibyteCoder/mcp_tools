"""Click composition root for human and agent command adapters."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from functools import partial
from typing import Any

import click
from db_cli_kit.stdio import enforce_utf8_stdio

from zentao_cli import __version__
from zentao_cli.domain import (
    DEFAULT_CONCURRENCY,
    MAX_CONCURRENCY,
    TIMEOUT_MIN,
    BackendName,
    CommandError,
    CommandResult,
    ErrorCode,
    Profile,
)
from zentao_cli.modules.bugs import render_create as bug_render_create
from zentao_cli.modules.bugs import render_export as bug_render_export
from zentao_cli.modules.bugs import render_list as bug_render_list
from zentao_cli.modules.bugs import render_options as bug_render_options
from zentao_cli.modules.bugs import render_resolution as bug_render_resolution
from zentao_cli.modules.bugs import render_view as bug_render_view
from zentao_cli.modules.catalog import render_catalog
from zentao_cli.modules.efforts import render_list as effort_render_list
from zentao_cli.modules.tasks import render_list as task_render_list
from zentao_cli.modules.tasks import render_show as task_render_show
from zentao_cli.workflows.daily import render_export as daily_render_export
from zentao_cli.workflows.daily import render_show as daily_render_show

from .access_commands import register_access
from .assignment_commands import register_assignment
from .bug_commands import register_bugs
from .capability_commands import register_capabilities
from .catalog_commands import register_catalog
from .comment_commands import register_comments
from .config_commands import register_config, render_profiles
from .context import AppContext
from .creation_commands import register_creation
from .errors import map_error
from .execution import profile_service
from .ops_commands import register_operations
from .output import emit_result, register_renderer
from .resolution_commands import register_resolution
from .resource_commands import register_resources
from .work_commands import register_work


def _command_name(args: list[str]) -> str:
    """Resolve command tokens only, excluding option values and resource IDs."""
    names: list[str] = []
    command: click.Command = cli
    index = 0
    while index < len(args) and isinstance(command, click.Group):
        value = args[index]
        index += 1
        if value.startswith("-"):
            option = next(
                (
                    param
                    for param in command.params
                    if isinstance(param, click.Option) and value.split("=", 1)[0] in param.opts
                ),
                None,
            )
            if option is not None and not option.is_flag and "=" not in value:
                index += option.nargs
            continue
        names.append(value)
        child = command.commands.get(value)
        if child is None:
            break
        command = child
    return ".".join(names) or "root"


class RootGroup(click.Group):
    def main(
        self,
        args: Sequence[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        **extra: Any,
    ) -> Any:
        actual = list(args) if args is not None else sys.argv[1:]
        if "--help" in actual or not actual:
            extra["obj"] = {"discovery": True}
        try:
            outcome = super().main(
                args=actual,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=False,
                **extra,
            )
            if isinstance(outcome, int) and outcome != 0:
                if standalone_mode:
                    raise SystemExit(outcome)
                raise click.exceptions.Exit(outcome)
            return outcome
        except click.ClickException as error:
            if "--json" not in actual:
                if standalone_mode:
                    error.show()
                    raise SystemExit(error.exit_code) from error
                raise
            error_context = getattr(error, "ctx", None)
            result = CommandResult.failure(
                _command_name(actual),
                CommandError(
                    ErrorCode.USAGE_ERROR,
                    error.format_message(),
                    details={"usage": error_context.get_usage() if error_context else ""},
                    exit_code=error.exit_code,
                ),
            )
            emit_result(result, json_mode=True)
            if standalone_mode:
                raise SystemExit(error.exit_code) from error
            raise click.exceptions.Exit(error.exit_code) from error
        except click.exceptions.Exit:
            raise
        except Exception as error:
            mapped = map_error(error)
            emit_result(
                CommandResult.failure(_command_name(actual), mapped),
                json_mode="--json" in actual,
            )
            if standalone_mode:
                raise SystemExit(mapped.exit_code) from error
            raise click.exceptions.Exit(mapped.exit_code) from error


def _effective_profile(
    profile_name: str | None,
    base_url: str | None,
    account: str | None,
    backend: str | None,
    timeout: float | None,
    verify_tls: bool | None,
) -> Profile:
    return profile_service().effective(
        name=profile_name,
        base_url=base_url,
        account=account,
        backend=backend,
        timeout=timeout,
        verify_tls=verify_tls,
    )


@click.group(cls=RootGroup, invoke_without_command=True)
@click.option("--profile", "profile_name", envvar="ZENTAO_PROFILE")
@click.option("--base-url", envvar="ZENTAO_BASE_URL")
@click.option("--account", envvar="ZENTAO_ACCOUNT")
@click.option("--backend", type=click.Choice([name.value for name in BackendName]))
@click.option("--timeout", type=click.FloatRange(min=TIMEOUT_MIN))
@click.option("--verify-tls/--no-verify-tls", default=None)
@click.option("--json", "json_mode", is_flag=True)
@click.option(
    "--concurrency",
    type=click.IntRange(min=1, max=MAX_CONCURRENCY),
    default=DEFAULT_CONCURRENCY,
)
@click.version_option(__version__)
@click.pass_context
def cli(
    ctx: click.Context,
    profile_name: str | None,
    base_url: str | None,
    account: str | None,
    backend: str | None,
    timeout: float | None,
    verify_tls: bool | None,
    json_mode: bool,
    concurrency: int,
) -> None:
    """Work with ZenTao resources through explicit domain commands."""
    ctx.obj = AppContext(
        profile=(
            Profile()
            if isinstance(ctx.obj, dict) and ctx.obj.get("discovery")
            else _effective_profile(profile_name, base_url, account, backend, timeout, verify_tls)
        ),
        json_mode=json_mode or not sys.stdout.isatty(),
        concurrency=concurrency,
    )
    if ctx.invoked_subcommand is None:
        click.echo(ctx.get_help())


system_group = click.Group(
    "system", help="Profiles, authentication, server diagnostics, and files."
)
project_group = click.Group("project", help="Projects, builds, and tasks.")
product_group = click.Group("product", help="Product catalog.")
qa_group = click.Group("qa", help="Quality assurance and bugs.")
org_group = click.Group("org", help="Organization identities.")
debug_group = click.Group("debug", help="Restricted raw reads and interactive exploration.")
ops_group = click.Group("ops", help="Apply plans and inspect or recover operation records.")
work_group = click.Group("work", help="Effort records and daily work summaries.")
for domain_group in (
    system_group,
    project_group,
    product_group,
    qa_group,
    org_group,
    debug_group,
    ops_group,
    work_group,
):
    cli.add_command(domain_group)

register_config(system_group)
register_access(system_group, org_group)
register_catalog(project_group, product_group)
bugs_group = register_bugs(qa_group)
register_creation(bugs_group)
register_resolution(bugs_group)
register_assignment(bugs_group)
register_comments(bugs_group)
register_capabilities(system_group)
register_operations(ops_group)
register_resources(system_group, debug_group, cli)
register_work(project_group, work_group)


for command_name in ("project.project.list", "product.product.list", "project.build.list"):
    register_renderer(command_name, partial(render_catalog, command_name))
for command_name, renderer in {
    "qa.bug.list": bug_render_list,
    "qa.bug.show": bug_render_view,
    "qa.bug.export": bug_render_export,
    "qa.bug.options": bug_render_options,
    "qa.bug.create": bug_render_create,
    "qa.bug.resolve": bug_render_resolution,
    "system.profile.list": render_profiles,
    "project.task.list": task_render_list,
    "project.task.show": task_render_show,
    "project.task.inspect": task_render_show,
    "work.effort.list": effort_render_list,
    "work.daily.show": daily_render_show,
    "work.daily.export": daily_render_export,
}.items():
    register_renderer(command_name, renderer)


def main() -> None:
    enforce_utf8_stdio()
    cli(prog_name="zentao-cli")


__all__ = ["AppContext", "cli", "main"]
