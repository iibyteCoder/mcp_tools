"""Task summaries and details for terminal readers."""

import click

from zentao_cli.domain.json import parse_json_object
from zentao_cli.rendering.table import render_table

from .models import Task, TaskListResult


def render_list(data: object) -> None:
    result = TaskListResult.model_validate(data)
    rows = [task.model_dump(mode="json") for task in result.items]
    render_table("Tasks", ("id", "name", "status", "assigned_to", "remaining"), rows)
    click.echo(f"Returned: {len(rows)}")
    if result.possibly_truncated:
        click.echo("More tasks may be available; increase --limit or narrow the scope.")


def render_show(data: object) -> None:
    document = parse_json_object(data)
    task = Task.model_validate(document.get("task", document))
    click.echo(f"Task #{task.id}: {task.name}")
    for name, value in (
        ("project_id", task.project_id),
        ("status", task.status),
        ("assigned_to", task.assigned_to),
        ("estimate", task.estimate),
        ("consumed", task.consumed),
        ("remaining", task.remaining),
    ):
        click.echo(f"{name}: {value}")
    if task.description:
        click.echo(task.description)
