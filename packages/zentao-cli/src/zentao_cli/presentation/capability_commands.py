"""Offline discovery of the implemented operation catalog."""

from __future__ import annotations

import click

from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute_local


def register_capabilities(system: click.Group) -> None:
    @system.group("capability")
    def capabilities() -> None:
        """Discover implemented operations; server permissions require object inspection."""

    @capabilities.command("list")
    @click.pass_obj
    def list_capabilities(context: AppContext) -> None:
        from zentao_cli.application.capabilities import capability_catalog

        execute_local(
            context,
            "system.capability.list",
            lambda: [item.model_dump(mode="json") for item in capability_catalog()],
        )

    @capabilities.command("show")
    @click.argument("operation")
    @click.pass_obj
    def show_capability(context: AppContext, operation: str) -> None:
        from zentao_cli.application.capabilities import capability_catalog

        def run() -> OperationResult:
            for item in capability_catalog():
                if item.operation == operation:
                    return item.model_dump(mode="json")
            raise CommandError(ErrorCode.CAPABILITY_UNAVAILABLE, "未注册的操作名称")

        execute_local(context, "system.capability.show", run)


__all__ = ["register_capabilities"]
