"""Resource-owned human-readable output."""

from rich.console import Console
from rich.table import Table

from zentao_cli.domain.json import parse_json_value

_console = Console()


def render_catalog(command: str, data: object) -> None:
    value = parse_json_value(data)
    rows = [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []
    table = Table(
        title={
            "project.project.list": "Projects",
            "product.product.list": "Products",
            "project.build.list": "Builds",
        }[command]
    )
    columns = (
        ("id", "name", "code", "status")
        if command == "project.project.list"
        else (
            "id",
            "name",
            "line",
            "status",
        )
        if command == "product.product.list"
        else ("id", "name", "project_id", "product_id")
    )
    for column in columns:
        table.add_column(column)
    for row in rows:
        table.add_row(*(str(row.get(column) or "") for column in columns))
    _console.print(table)
