"""Resource-owned human-readable output.

Every renderer takes `object` and validates its own shape: the renderer registry
is `Callable[[object], None]`, and the payload reaches it after sanitization, so
a renderer must never assume a caller-side type it did not check itself.
"""

import json
from collections.abc import Mapping

import click

from zentao_cli.domain.access import DomainModel
from zentao_cli.rendering.table import render_table

from .models import BugSummary

_BUG_COLUMNS: tuple[str, ...] = ("id", "title", "status", "severity", "priority", "assigned_to")


class _BugListInput(DomainModel):
    """Renderer projection: the table only needs the rows; the envelope count may follow."""

    bugs: tuple[BugSummary, ...]
    returned: int | None = None


def render_list(data: object) -> None:
    payload = _BugListInput.model_validate(data)
    rows: list[Mapping[str, object]] = []
    for bug in payload.bugs:
        values = bug.model_dump(mode="json")
        rows.append({column: str(values.get(column) or "") for column in _BUG_COLUMNS})
    render_table("Bugs", _BUG_COLUMNS, rows)
    click.echo(f"Returned: {len(rows)}")


def render_view(data: object) -> None:
    rows = data if isinstance(data, list) else [data]
    for row in rows:
        if not isinstance(row, dict):
            click.echo(str(row))
            continue
        click.echo(f"Bug #{row.get('id', '?')}: {row.get('title', '')}")
        for field in ("status", "severity", "priority", "bug_type"):
            if field in row:
                click.echo(f"{field}: {row[field]}")
        if "steps_markdown" in row:
            click.echo(str(row["steps_markdown"]))
        if "actions" in row:
            click.echo(f"timeline events: {len(row['actions'])}")
            for action in row["actions"]:
                actor = action.get("actor", {})
                click.echo(
                    f"#{action.get('id', '?')} {action.get('date', '')} "
                    f"{actor.get('name') or actor.get('account', '')}: "
                    f"{action.get('action_label') or action.get('action', '')}"
                )
                comment = action.get("comment_markdown") or action.get("comment_text")
                if comment:
                    click.echo(comment)
                for change in action.get("histories", []):
                    old = change.get("old_display") or change.get("old", "")
                    new = change.get("new_display") or change.get("new", "")
                    click.echo(f"  {change.get('field', '')}: {old} → {new}")
        for section in ("context", "lifecycle", "counts", "attachments", "fields"):
            if section in row:
                click.echo(f"{section}: {json.dumps(row[section], ensure_ascii=False, indent=2)}")
        if "vendor" in row:
            click.echo("Vendor payload available (use --json for exact source facts).")


def render_export(data: object) -> None:
    if not isinstance(data, dict):
        click.echo(str(data))
        return
    click.echo(f"Root: {data.get('root', '')}")
    click.echo(f"Succeeded: {data.get('succeeded', 0)} / {data.get('requested', 0)}")
    failures = data.get("failed", [])
    if failures:
        click.echo(f"Failed: {len(failures)}")


def render_resolution(data: object) -> None:
    if not isinstance(data, dict):
        click.echo(str(data))
        return
    facts = data.get("after", data)
    if "bug_id" in data or "bug_id" in facts:
        click.echo(f"Bug #{data.get('bug_id', facts.get('bug_id'))}: {facts.get('status', '')}")
        click.echo(f"Resolution: {facts.get('resolution') or '(none)'}")
    if "plan" in data:
        frozen = data["plan"]
        if "intent" in frozen:
            click.echo(f"Bug #{frozen['intent']['bug_id']}")
        if "operation_id" in frozen:
            click.echo(f"Operation: {frozen['operation_id']}")
        click.echo("Resolution plan:")
        for key, value in frozen.get("plan", frozen).get("payload", {}).items():
            click.echo(f"  {key}: {value}")
    if data.get("operation_id"):
        click.echo(f"Operation: {data['operation_id']}")
    if data.get("output"):
        click.echo(f"Plan file: {data['output']}")
    if "verified" in data:
        click.echo(f"Verified: {data['verified']}")


def render_options(data: object) -> None:
    """Show the server-provided creation form without hiding any option set."""

    if not isinstance(data, dict):
        click.echo(str(data))
        return
    project = data.get("project_id")
    scope = f"product {data.get('product_id', '?')}"
    click.echo(f"Scope: {scope}" + (f" / project {project}" if project else ""))
    defaults = data.get("defaults", {})
    if isinstance(defaults, dict):
        click.echo(
            "Defaults: "
            f"type={defaults.get('type', '')} "
            f"version={defaults.get('version', '')} "
            f"severity={defaults.get('severity', '')} "
            f"priority={defaults.get('priority', '')}"
        )
    for field in ("types", "versions", "severities", "priorities"):
        options = data.get(field, [])
        rendered = ", ".join(
            f"{item.get('value')}={item.get('label')}"
            if item.get("label")
            else str(item.get("value"))
            for item in options
            if isinstance(item, dict)
        )
        click.echo(f"{field.capitalize()}: {rendered or '(none)'}")
    modules = data.get("modules", [])
    click.echo(f"Modules: {len(modules) if isinstance(modules, list) else 0}")
    assignees = data.get("assignees", [])
    evidence = data.get("assignee_evidence", "")
    click.echo(f"Assignees: {len(assignees) if isinstance(assignees, list) else 0} ({evidence})")
    truncated = data.get("truncated", [])
    if truncated:
        click.echo(f"Truncated: {', '.join(str(item) for item in truncated)}")


def render_create(data: object) -> None:
    """Show a frozen create plan or its verified three-state result."""

    if not isinstance(data, dict):
        click.echo(str(data))
        return
    plan = data.get("plan")
    if isinstance(plan, dict):
        _show_create_plan(plan)
        if data.get("output"):
            click.echo(f"Plan file: {data['output']}")
        return
    if isinstance(data.get("payload"), dict):
        _show_create_plan(data)
        return
    if "outcome" in data:
        click.echo(
            f"Outcome: {data.get('outcome')} bug_id={data.get('bug_id')}"
            f" adopted={data.get('adopted', False)}"
        )
        mismatched = data.get("mismatched", [])
        if mismatched:
            for item in mismatched:
                if isinstance(item, dict):
                    click.echo(
                        f"Mismatch {item.get('field')}: expected={item.get('expected')}"
                        f" actual={item.get('actual')}"
                    )
        opened = data.get("opened_action_id")
        if opened is not None:
            click.echo(f"Opened action: {opened}")
        return
    click.echo(str(data))


def _show_create_plan(plan: Mapping[str, object]) -> None:
    """Render one frozen create document; the journal keeps the exact source."""

    payload = plan.get("payload")
    click.echo(f"Plan: {plan.get('operation_id', '?')}")
    if not isinstance(payload, dict):
        return
    precondition = plan.get("precondition", {})
    click.echo(
        f"Target: product {payload.get('product')} / project {payload.get('project')}"
        f" / module {payload.get('module')} / branch {payload.get('branch')}"
    )
    click.echo(
        f"Bug: type={payload.get('type')} severity={payload.get('severity')}"
        f" pri={payload.get('pri')} assignedTo={payload.get('assignedTo') or '(none)'}"
    )
    click.echo(f"Title: {payload.get('title', '')}")
    if isinstance(precondition, dict):
        similar = precondition.get("existing_bugs", [])
        click.echo(
            f"Precondition: before_max_bug_id={precondition.get('before_max_bug_id')}"
            f" existing_bugs={len(similar) if isinstance(similar, list) else 0}"
            f" opened_build_source={precondition.get('opened_build_source')}"
            f" assignee_evidence={precondition.get('assignee_evidence')}"
        )
