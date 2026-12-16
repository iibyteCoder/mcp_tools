"""Bug creation form discovery and the plan/execute create command."""

from __future__ import annotations

from pathlib import Path

import click

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.application import ZentaoApplication
from zentao_cli.modules.bugs.constants import (
    BUG_PRIORITY_MAX,
    BUG_PRIORITY_MIN,
    BUG_SEVERITY_MAX,
    BUG_SEVERITY_MIN,
)
from zentao_cli.modules.bugs.creation_models import BugCreateDraft, BugCreationOptions
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute


def register_creation(bugs_group: click.Group) -> None:
    @bugs_group.command("options")
    @click.option("--product-id", required=True, type=click.IntRange(min=1))
    @click.option("--project-id", type=click.IntRange(min=1))
    @click.pass_obj
    def bug_options(context: AppContext, product_id: int, project_id: int | None) -> None:
        """Discover the live Bug creation form options (read-only)."""

        async def run(app: ZentaoApplication) -> BugCreationOptions:
            return await app.bug_creation.options(product_id, project_id)

        execute(context, "qa.bug.options", run)

    @bugs_group.command("create")
    @click.option("--product-id", required=True, type=click.IntRange(min=1))
    @click.option("--title", required=True)
    @click.option("--steps")
    @click.option("--steps-file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
    @click.option("--type", "bug_type")
    @click.option("--severity", type=click.IntRange(min=BUG_SEVERITY_MIN, max=BUG_SEVERITY_MAX))
    @click.option("--priority", type=click.IntRange(min=BUG_PRIORITY_MIN, max=BUG_PRIORITY_MAX))
    @click.option("--assigned-to")
    @click.option("--module-id", type=click.IntRange(min=0))
    @click.option("--project-id", type=click.IntRange(min=1))
    @click.option("--branch")
    @click.option("--opened-build", multiple=True)
    @click.option("--mailto", multiple=True)
    @click.option("--keywords")
    @click.option("--deadline")
    @click.option(
        "--image",
        "images",
        multiple=True,
        type=click.Path(exists=True, dir_okay=False, path_type=Path),
        help="PNG screenshot to embed in the steps (repeatable).",
    )
    @click.option("--plan-out", type=click.Path(dir_okay=False, path_type=Path))
    @click.option("--execute", "execute_mode", is_flag=True, help="Submit the frozen plan.")
    @click.pass_obj
    def bug_create(
        context: AppContext,
        product_id: int,
        title: str,
        steps: str | None,
        steps_file: Path | None,
        bug_type: str | None,
        severity: int | None,
        priority: int | None,
        assigned_to: str | None,
        module_id: int | None,
        project_id: int | None,
        branch: str | None,
        opened_build: tuple[str, ...],
        mailto: tuple[str, ...],
        keywords: str | None,
        deadline: str | None,
        images: tuple[Path, ...],
        plan_out: Path | None,
        execute_mode: bool,
    ) -> None:
        """Plan one Bug creation; `--execute` submits it exactly once."""

        if (steps is None) == (steps_file is None):
            raise click.UsageError("必须且只能选择 steps 或 steps-file")
        if plan_out is not None and plan_out.exists():
            raise click.UsageError("计划输出文件已存在，请使用新路径")
        if steps is not None:
            body = steps
        else:
            assert steps_file is not None  # the mutual exclusion check above
            body = steps_file.read_text(encoding="utf-8-sig")
        draft = BugCreateDraft(
            product_id=product_id,
            project_id=project_id,
            module_id=module_id or 0,
            branch=branch or "",
            title=title,
            steps=body,
            type=bug_type or "",
            severity=severity,
            priority=priority,
            assigned_to=assigned_to or "",
            opened_build=opened_build,
            mailto=mailto,
            keywords=(keywords,) if keywords else (),
            deadline=deadline or "",
        )

        async def run(app: ZentaoApplication) -> OperationResult:
            plan = await app.bug_ops.creation.plan_document(draft, images)
            if plan_out is not None:
                write_json_atomic(plan_out, plan)
            if execute_mode:
                return await app.ops.apply(plan)
            return {
                "plan": plan,
                "output": str(plan_out.resolve()) if plan_out is not None else None,
            }

        execute(context, "qa.bug.create", run)


__all__ = ["register_creation"]
