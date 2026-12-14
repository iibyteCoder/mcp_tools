"""Work effort records for terminal readers."""

import click

from zentao_cli.rendering.table import render_table

from .models import EffortListResult


def render_list(data: object) -> None:
    result = EffortListResult.model_validate(data)
    rows = [record.model_dump(mode="json") for record in result.items]
    render_table(
        "Effort", ("id", "task_id", "work_date", "account", "hours", "remaining", "work"), rows
    )
    click.echo(f"Returned: {len(rows)}")
