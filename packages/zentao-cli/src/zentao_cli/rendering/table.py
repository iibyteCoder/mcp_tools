"""A flat table primitive for resource-owned renderers."""

from collections.abc import Mapping, Sequence

from rich.console import Console
from rich.table import Table


def render_table(title: str, columns: Sequence[str], rows: Sequence[Mapping[str, object]]) -> None:
    table = Table(title=title)
    for column in columns:
        table.add_column(column)
    for row in rows:
        table.add_row(*(str(row.get(column, "")) for column in columns))
    Console().print(table)
