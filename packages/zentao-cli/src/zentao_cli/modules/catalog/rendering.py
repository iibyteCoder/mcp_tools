"""Resource-owned human-readable output."""

from collections.abc import Iterable, Mapping

from pydantic import TypeAdapter

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.catalog.builds import BuildReference
from zentao_cli.modules.catalog.models import ProductSummary, ProjectSummary
from zentao_cli.rendering.table import render_table

_PROJECT_COLUMNS: tuple[str, ...] = ("id", "name", "code", "status")
_PRODUCT_COLUMNS: tuple[str, ...] = ("id", "name", "line", "status")
_BUILD_COLUMNS: tuple[str, ...] = ("id", "name", "project_id", "product_id")


def _table_rows(
    items: Iterable[DomainModel], columns: tuple[str, ...]
) -> list[Mapping[str, object]]:
    rows: list[Mapping[str, object]] = []
    for item in items:
        values = item.model_dump(mode="json")
        rows.append({column: str(values.get(column) or "") for column in columns})
    return rows


def render_catalog(command: str, data: object) -> None:
    match command:
        case "project.project.list":
            projects = TypeAdapter(list[ProjectSummary]).validate_python(data)
            render_table(
                "Projects", _PROJECT_COLUMNS, _table_rows(projects, _PROJECT_COLUMNS)
            )
        case "product.product.list":
            products = TypeAdapter(list[ProductSummary]).validate_python(data)
            render_table(
                "Products", _PRODUCT_COLUMNS, _table_rows(products, _PRODUCT_COLUMNS)
            )
        case "project.build.list":
            builds = TypeAdapter(list[BuildReference]).validate_python(data)
            render_table("Builds", _BUILD_COLUMNS, _table_rows(builds, _BUILD_COLUMNS))
        case _:
            raise ValueError(f"Unsupported catalog command: {command}")
