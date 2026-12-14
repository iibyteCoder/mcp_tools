"""Pure Bug resolution rules used by planning and recovery."""

from __future__ import annotations

from collections.abc import Mapping

from pydantic import JsonValue

from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.enums import BugActionType, BugVendorField
from zentao_cli.modules.bugs.models import BugDetail, BugStatus
from zentao_cli.modules.bugs.permissions import permission_denied
from zentao_cli.modules.bugs.resolution_models import Resolution, ResolveIntent
from zentao_cli.modules.catalog.builds import BuildReference
from zentao_cli.modules.catalog.models import EntityReference


def allowed_builds(detail: BugDetail) -> tuple[BuildReference, ...]:
    raw_builds = parse_json_object(detail.raw).get("builds")
    project_id = _reference_id(detail.context.project)
    product_id = _reference_id(detail.context.product)
    result = [
        BuildReference(
            id="trunk",
            name="trunk",
            project_id=project_id,
            product_id=product_id,
        )
    ]
    if not isinstance(raw_builds, Mapping):
        return tuple(result)
    for identifier, value in raw_builds.items():
        build_id = str(identifier)
        if build_id == "trunk":
            continue
        raw = value if isinstance(value, Mapping) else {}
        result.append(
            BuildReference(
                id=build_id,
                name=str(raw.get("name") or raw.get("title") or value or build_id),
                project_id=_integer(raw.get("project")) or project_id,
                product_id=_integer(raw.get("product")) or product_id,
            )
        )
    return tuple(result)


def resolution_facts(detail: BugDetail) -> JsonObject:
    return {
        "bug_id": detail.id,
        "title": detail.title,
        "status": detail.status,
        "resolution": str(detail.fields.get("resolution") or ""),
        "resolved_build": parse_json_object(detail.context.resolved_build.model_dump(mode="json"))
        if detail.context.resolved_build
        else None,
        "assigned_to": parse_json_object(detail.lifecycle.assigned_to.model_dump(mode="json"))
        if detail.lifecycle.assigned_to
        else None,
        "allowed_resolutions": [resolution.value for resolution in Resolution],
        "allowed_builds": [
            parse_json_object(item.model_dump(mode="json")) for item in allowed_builds(detail)
        ],
    }


def matches_resolution(
    detail: BugDetail, intent: ResolveIntent, selected_build_id: str | None
) -> bool:
    if (
        detail.id != intent.bug_id
        or detail.status != BugStatus.RESOLVED
        or intent.resolution is None
    ):
        return False
    if str(detail.fields.get("resolution") or "") != intent.resolution.value:
        return False
    if selected_build_id:
        resolved = detail.context.resolved_build
        if resolved is None or (
            str(resolved.id) != selected_build_id and resolved.name != selected_build_id
        ):
            return False
    if intent.assigned_to:
        assigned = detail.lifecycle.assigned_to
        if assigned is None or assigned.account != intent.assigned_to:
            return False
    if intent.duplicate_bug is not None:
        duplicate = detail.fields.get("duplicateBug")
        if str(duplicate or "") != str(intent.duplicate_bug):
            return False
    return True


def _integer(value: JsonValue) -> int | None:
    try:
        return int(value) if isinstance(value, (str, int, float)) and value != "" else None
    except (TypeError, ValueError):
        return None


def _reference_id(reference: EntityReference | None) -> int | None:
    return _integer(reference.id) if reference is not None else None


def resolution_permission_denied(detail: BugDetail) -> bool:
    return permission_denied(detail.raw.get(BugVendorField.CAN_RESOLVE.value))


def has_resolution_action(detail: BugDetail, expected_comment: str) -> bool:
    resolved = [
        action for action in detail.actions if action.action.casefold() == BugActionType.RESOLVED
    ]
    if not expected_comment:
        return bool(resolved)
    return any(action.comment_text == expected_comment for action in resolved)
