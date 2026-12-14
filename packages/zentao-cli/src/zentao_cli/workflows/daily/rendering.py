"""Daily effort report summaries for terminal readers."""

import click

from zentao_cli.rendering.table import render_table

from .models import DailyExportResult, DailyReport


def render_show(value: object) -> None:
    data = DailyReport.model_validate(value)
    click.echo(f"Daily report: {data.work_date} / {data.account}")
    click.echo(f"Hours: {data.hours}")
    render_table(
        "Recorded work",
        ("task_id", "hours", "work"),
        [item.model_dump(mode="json") for item in data.items],
    )
    click.echo(f"Coverage: {data.coverage}")
    if not data.complete:
        click.echo("Partial result: some tasks or projects could not be read completely.")
        render_table(
            "Read failures",
            ("kind", "id", "code"),
            [failure.model_dump(mode="json") for failure in data.failures],
        )


def render_export(value: object) -> None:
    data = DailyExportResult.model_validate(value)
    click.echo(f"Output: {data.output}")
    click.echo(f"Records: {data.count}; Hours: {data.hours}")
    if not data.complete:
        click.echo("Export contains a partial result; see its coverage and failures.")
