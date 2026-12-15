"""Read-only Bug creation form discovery command."""

from __future__ import annotations

import click

from zentao_cli.application import ZentaoApplication
from zentao_cli.modules.bugs.creation_models import BugCreationOptions

from .context import AppContext
from .execution import execute


def register_creation(bugs_group: click.Group) -> None:
    @bugs_group.command("options")
    @click.option("--product-id", required=True, type=click.IntRange(min=1))
    @click.option("--project-id", type=click.IntRange(min=1))
    @click.pass_obj
    def bug_options(
        context: AppContext, product_id: int, project_id: int | None
    ) -> None:
        """Discover the live Bug creation form options (read-only)."""

        async def run(app: ZentaoApplication) -> BugCreationOptions:
            return await app.bug_creation.options(product_id, project_id)

        execute(context, "qa.bug.options", run)


__all__ = ["register_creation"]
