"""Anti-corruption mapping from vendor detail payloads to domain models."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from zentao_cli.domain import ApiError
from zentao_cli.modules.bugs.adapters.content import (
    file_references,
    html_to_markdown,
    html_to_text,
    image_file_ids,
)
from zentao_cli.modules.bugs.enums import BugActionType
from zentao_cli.modules.bugs.models import (
    AttachmentReference,
    BugAction,
    BugContext,
    BugDetail,
    BugLifecycle,
    BugStatus,
    HistoryChange,
)
from zentao_cli.modules.bugs.resolution_models import Resolution
from zentao_cli.modules.catalog.models import EntityReference, PersonReference

ACTION_LABELS: dict[str, str] = {
    BugActionType.OPENED: "创建",
    BugActionType.EDITED: "编辑",
    BugActionType.ASSIGNED: "指派",
    BugActionType.RESOLVED: "解决",
    BugActionType.CLOSED: "关闭",
    BugActionType.ACTIVATED: "激活",
    BugActionType.COMMENTED: "评论",
    BugActionType.UNLINKED_FROM_BUILD: "从版本移除",
    BugActionType.LINKED_TO_BUILD: "关联版本",
}

RESOLUTION_LABELS: dict[str, str] = {
    Resolution.FIXED: "已修复",
    Resolution.BY_DESIGN: "设计如此",
    Resolution.DUPLICATE: "重复 Bug",
    Resolution.EXTERNAL: "外部原因",
    Resolution.POSTPONED: "延期处理",
    Resolution.WILL_NOT_FIX: "不予解决",
    Resolution.NOT_REPRO: "无法重现",
}

STATUS_LABELS: dict[str, str] = {
    BugStatus.ACTIVE: "激活",
    BugStatus.RESOLVED: "已解决",
    BugStatus.CLOSED: "已关闭",
}


def _records(value: Any) -> tuple[Mapping[str, Any], ...]:
    candidates = (
        value.values() if isinstance(value, Mapping) else value if isinstance(value, list) else ()
    )
    return tuple(item for item in candidates if isinstance(item, Mapping))


def _integer(value: Any) -> int | None:
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _text(value: Any) -> str:
    return "" if value is None else str(value)


def _person(account: Any, users: Mapping[str, Any]) -> PersonReference | None:
    value = _text(account)
    return PersonReference(account=value, name=_text(users.get(value))) if value else None


def _entity(identifier: Any, name: Any = "") -> EntityReference | None:
    identifier_text, name_text = _text(identifier), _text(name)
    if identifier_text in {"", "0"} and not name_text:
        return None
    numeric = _integer(identifier)
    return EntityReference(
        id=numeric if numeric is not None else identifier_text or None, name=name_text
    )


def _catalog_name(catalog: Mapping[str, Any], identifier: Any) -> str:
    item = catalog.get(_text(identifier))
    return (
        _text(item.get("name") or item.get("title")) if isinstance(item, Mapping) else _text(item)
    )


def _history_display(
    field: str, value: Any, users: Mapping[str, Any], builds: Mapping[str, Any]
) -> str:
    raw = _text(value)
    if not raw:
        return ""
    if field in {"assignedTo", "openedBy", "resolvedBy", "closedBy", "lastEditedBy"}:
        person = _person(raw, users)
        if person and person.name:
            return f"{person.name}（{person.account}）"
    if field in {"openedBuild", "resolvedBuild"}:
        names = [
            f"{_catalog_name(builds, item)}（{item}）" if _catalog_name(builds, item) else item
            for item in raw.strip(",").split(",")
            if item
        ]
        return "、".join(names)
    if field == "resolution":
        return f"{RESOLUTION_LABELS.get(raw, raw)}（{raw}）"
    if field == "status":
        return f"{STATUS_LABELS.get(raw, raw)}（{raw}）"
    return raw


def _actions(
    data: Mapping[str, Any], users: Mapping[str, Any], builds: Mapping[str, Any]
) -> tuple[BugAction, ...]:
    result: list[BugAction] = []
    for raw in _records(data.get("actions")):
        histories = tuple(
            HistoryChange(
                id=_integer(item.get("id")),
                action_id=_integer(item.get("action")),
                field=_text(item.get("field")),
                old=_text(item.get("old")),
                new=_text(item.get("new")),
                old_display=_history_display(
                    _text(item.get("field")), item.get("old"), users, builds
                ),
                new_display=_history_display(
                    _text(item.get("field")), item.get("new"), users, builds
                ),
                diff=_text(item.get("diff")),
                raw=item,
            )
            for item in _records(raw.get("history"))
        )
        comment, action = _text(raw.get("comment")), _text(raw.get("action"))
        extra = _text(raw.get("extra"))
        result.append(
            BugAction(
                id=_integer(raw.get("id")),
                action=action,
                action_label=ACTION_LABELS.get(action, action or "未知操作"),
                actor=_person(raw.get("actor"), users) or PersonReference(),
                date=_text(raw.get("date")),
                comment_html=comment,
                comment_text=html_to_text(comment),
                comment_markdown=html_to_markdown(comment),
                image_file_ids=image_file_ids(comment),
                extra=extra,
                extra_text=html_to_text(extra),
                target=_person(extra, users) if action == "assigned" else None,
                histories=histories,
                raw=raw,
            )
        )
    return tuple(result)


def _context(
    data: Mapping[str, Any], bug: Mapping[str, Any], builds: Mapping[str, Any]
) -> BugContext:
    module_raw = data.get("bugModule")
    module = (
        _entity(module_raw.get("id"), module_raw.get("name"))
        if isinstance(module_raw, Mapping)
        else _entity(bug.get("module"), module_raw)
    )
    module_path = tuple(
        EntityReference(id=_integer(item.get("id")), name=_text(item.get("name")))
        for item in _records(data.get("modulePath"))
    )
    opened_builds = tuple(
        entity
        for build_id in _text(bug.get("openedBuild")).strip(",").split(",")
        if build_id
        for entity in (_entity(build_id, _catalog_name(builds, build_id)),)
        if entity is not None
    )
    resolved_id = bug.get("resolvedBuild")
    return BugContext(
        product=_entity(bug.get("product") or data.get("productID"), data.get("productName")),
        project=_entity(bug.get("project"), bug.get("projectName")),
        branch=_entity(bug.get("branch"), data.get("branchName")),
        module=module,
        module_path=module_path,
        plan=_entity(bug.get("plan"), bug.get("planName")),
        story=_entity(bug.get("story"), bug.get("storyTitle")),
        task=_entity(bug.get("task"), bug.get("taskName")),
        opened_builds=opened_builds,
        resolved_build=_entity(resolved_id, _catalog_name(builds, resolved_id)),
    )


def _attachments(
    bug: Mapping[str, Any], actions: tuple[BugAction, ...], users: Mapping[str, Any]
) -> tuple[AttachmentReference, ...]:
    items: dict[tuple[int, str], dict[str, Any]] = {}

    def add(
        file_id: int, extension: str, source: str, raw: Mapping[str, Any] | None = None
    ) -> None:
        current = items.setdefault((file_id, extension.lower()), {"sources": [], "raw": {}})
        if source not in current["sources"]:
            current["sources"].append(source)
        if raw:
            current["raw"] = raw

    for file_id, extension in file_references(_text(bug.get("steps"))):
        add(file_id, extension, "steps")
    for action in actions:
        for file_id, extension in file_references(action.comment_html):
            add(file_id, extension, f"action:{action.id or 'unknown'}")
    for raw in _records(bug.get("files")):
        metadata_id = _integer(raw.get("id"))
        extension = _text(raw.get("extension")).lower()
        if metadata_id is not None and extension:
            add(metadata_id, extension, "metadata", raw)

    result: list[AttachmentReference] = []
    for (file_id, extension), discovered in items.items():
        raw = discovered["raw"]
        result.append(
            AttachmentReference(
                id=file_id,
                extension=extension,
                title=_text(raw.get("title")),
                size=_integer(raw.get("size")),
                added_by=_person(raw.get("addedBy"), users),
                added_date=_text(raw.get("addedDate")),
                web_path=_text(raw.get("webPath")),
                sources=tuple(discovered["sources"]),
                raw=raw,
            )
        )
    return tuple(result)


def build_bug_detail(data: Mapping[str, Any]) -> BugDetail:
    """构造稳定详情，同时完整保留服务端原始响应。"""
    bug_value = data.get("bug", data)
    if not isinstance(bug_value, Mapping):
        raise ApiError("Bug 详情中缺少 bug 对象")
    bug = bug_value
    actual_id = _integer(bug.get("id"))
    if actual_id is None:
        raise ApiError("Bug 详情缺少有效 ID")
    users_value, builds_value = data.get("users"), data.get("builds")
    users = users_value if isinstance(users_value, Mapping) else {}
    builds = builds_value if isinstance(builds_value, Mapping) else {}
    actions, steps = _actions(data, users, builds), _text(bug.get("steps"))
    return BugDetail(
        id=actual_id,
        title=_text(bug.get("title")),
        status=_text(bug.get("status")),
        severity=_integer(bug.get("severity")),
        priority=_integer(bug.get("pri")),
        bug_type=_text(bug.get("type")),
        steps=steps,
        steps_text=html_to_text(steps),
        steps_markdown=html_to_markdown(steps),
        context=_context(data, bug, builds),
        lifecycle=BugLifecycle(
            opened_by=_person(bug.get("openedBy"), users),
            opened_date=_text(bug.get("openedDate")),
            assigned_to=_person(bug.get("assignedTo"), users),
            assigned_date=_text(bug.get("assignedDate")),
            resolved_by=_person(bug.get("resolvedBy"), users),
            resolved_date=_text(bug.get("resolvedDate")),
            closed_by=_person(bug.get("closedBy"), users),
            closed_date=_text(bug.get("closedDate")),
            last_edited_by=_person(bug.get("lastEditedBy"), users),
            last_edited_date=_text(bug.get("lastEditedDate")),
        ),
        attachments=_attachments(bug, actions, users),
        actions=actions,
        fields=bug,
        raw=data,
    )


__all__ = ["ACTION_LABELS", "RESOLUTION_LABELS", "build_bug_detail"]
