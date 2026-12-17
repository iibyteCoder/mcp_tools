"""Journaled operation apply, inspection, verification and resume commands."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

import click

from zentao_cli.application import ZentaoApplication
from zentao_cli.domain import CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import parse_json_object
from zentao_cli.platform.operations.models import OperationResult

from .context import AppContext
from .execution import execute


def register_operations(ops: click.Group) -> None:
    @ops.command("apply")
    @click.option(
        "--plan-file", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path)
    )
    @click.pass_obj
    def apply_operation(context: AppContext, plan_file: Path) -> None:
        async def run(app: ZentaoApplication) -> OperationResult:
            plan = parse_json_object(json.loads(plan_file.read_text(encoding="utf-8-sig")))
            if not isinstance(plan, dict):
                raise CommandError(ErrorCode.INVALID_PLAN, "计划必须为 JSON 对象")
            return await app.ops.apply(plan)

        execute(context, "ops.apply", run)

    @ops.command("show")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def show_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.show", lambda app: app.ops.show(str(operation_id)))

    @ops.command("verify")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def verify_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.verify", lambda app: app.ops.verify(str(operation_id)))

    @ops.command("resume")
    @click.argument("operation_id", type=click.UUID)
    @click.pass_obj
    def resume_operation(context: AppContext, operation_id: UUID) -> None:
        execute(context, "ops.resume", lambda app: app.ops.resume(str(operation_id)))


__all__ = ["register_operations"]
