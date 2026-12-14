"""Project and product catalog command adapters."""

import click

from zentao_cli.application import ZentaoApplication
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.catalog.builds import BuildQuery

from .context import AppContext
from .execution import execute


def register_catalog(project: click.Group, product: click.Group) -> None:
    @project.group("project")
    def projects_group() -> None:
        """Discover visible projects."""

    @projects_group.command("list")
    @click.option("--search")
    @click.pass_obj
    def projects_list(context: AppContext, search: str | None) -> None:
        async def run(app: ZentaoApplication) -> list[JsonObject]:
            return [
                parse_json_object(item.model_dump(mode="json"))
                for item in await app.catalog.projects(search)
            ]

        execute(context, "project.project.list", run)

    @product.group("product")
    def products_group() -> None:
        """Discover visible products."""

    @products_group.command("list")
    @click.option("--search")
    @click.pass_obj
    def products_list(context: AppContext, search: str | None) -> None:
        async def run(app: ZentaoApplication) -> list[JsonObject]:
            return [
                parse_json_object(item.model_dump(mode="json"))
                for item in await app.catalog.products(search)
            ]

        execute(context, "product.product.list", run)

    @project.group("build")
    def builds_group() -> None:
        """Discover builds available to projects or products."""

    @builds_group.command("list")
    @click.option("--project-id", type=click.IntRange(min=1))
    @click.option("--product-id", type=click.IntRange(min=1))
    @click.option("--search")
    @click.pass_obj
    def builds_list(
        context: AppContext,
        project_id: int | None,
        product_id: int | None,
        search: str | None,
    ) -> None:
        if (project_id is None) == (product_id is None):
            raise click.UsageError("--project-id 与 --product-id 必须且只能指定一个")
        query = BuildQuery(project_id=project_id, product_id=product_id, search=search)

        async def run(app: ZentaoApplication) -> list[JsonObject]:
            return [
                parse_json_object(item.model_dump(mode="json"))
                for item in await app.catalog.builds(query)
            ]

        execute(context, "project.build.list", run)


__all__ = ["register_catalog"]
