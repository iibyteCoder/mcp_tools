"""ZenTao OSS 12.4.2 task contracts (upstream 93581b34).

Source: https://github.com/easysoft/zentaopms/tree/93581b34b4edd3d42ab509cb401b946e562afcac/module/task
Task edit and finish are full forms: preserve server defaults, reject
multiple-person tasks and post exactly the declared field set.
"""

from collections.abc import Mapping
from typing import Final

from pydantic import JsonValue

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.http import (
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    JSON_MEDIA_TYPE,
    decode_json,
    raise_http,
    utf8_form,
)
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.domain import ApiError, BackendState, CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object

from .enums import TaskActionField, TaskError, TaskField, TaskVendorField, TaskWriteAction
from .limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT, TASK_PAGE_SIZE
from .models import Task, TaskAction, TaskEdit, TaskPrecondition
from .write_models import EMPTY_DATE
from .write_specs import TASK_FORM_FIELDS, action_spec

_TASK_KEY: Final = "task"
_ACTIONS_KEY: Final = "actions"

# Vendor defaults for keys the JSON view may omit; the form needs every key.
_FORM_DEFAULTS: Final[Mapping[TaskVendorField, str]] = {
    TaskVendorField.MODULE: "0",
    TaskVendorField.STORY: "0",
    TaskVendorField.PARENT: "0",
    TaskVendorField.TYPE: "devel",
    TaskVendorField.PRI: "3",
    TaskVendorField.EST_STARTED: EMPTY_DATE,
    TaskVendorField.DEADLINE: EMPTY_DATE,
}

# TaskEdit field -> vendor key; the v1 edit path keeps its original payload.
_LEGACY_EDIT_FIELDS: Final[Mapping[TaskField, TaskVendorField]] = {
    TaskField.NAME: TaskVendorField.NAME,
    TaskField.ASSIGNED_TO: TaskVendorField.ASSIGNED_TO,
    TaskField.REMAINING: TaskVendorField.LEFT,
    TaskField.DESCRIPTION: TaskVendorField.DESC,
}


def rows(value: JsonValue) -> list[JsonObject]:
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        raise ApiError("Expected a vendor record collection")
    result: list[JsonObject] = []
    for row in value:
        if not isinstance(row, dict):
            raise ApiError("Expected a vendor record collection")
        result.append(row)
    return result


def task_model(raw: JsonObject) -> Task:
    return Task.model_validate(
        {
            "id": raw["id"],
            "project_id": raw["project"],
            "name": raw["name"],
            "status": raw["status"],
            "assigned_to": raw.get("assignedTo", ""),
            "estimate": raw.get("estimate", 0),
            "consumed": raw.get("consumed", 0),
            "remaining": raw.get("left", 0),
            "last_edited": raw.get("lastEditedDate", ""),
            "description": raw.get("desc", ""),
            "parent_id": raw.get("parent", 0),
            "story_id": raw.get("story", 0),
            "opened_by": raw.get("openedBy", ""),
        }
    )


def action_model(raw: JsonObject) -> TaskAction:
    try:
        return TaskAction(
            id=int(str(raw[TaskActionField.ID.value])),
            actor=str(raw.get(TaskActionField.ACTOR.value, "")),
            action=str(raw.get(TaskActionField.ACTION.value, "")),
            comment=str(raw.get(TaskActionField.COMMENT.value, "")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ApiError("Task action record is malformed") from error


def form_fields(raw: JsonObject) -> dict[str, str]:
    """The whole editable form: server values, declared defaults, never "None"."""
    fields: dict[str, str] = {}
    for key in TASK_FORM_FIELDS:
        value = raw.get(key.value)
        fields[key.value] = str(value if value is not None else _FORM_DEFAULTS.get(key, ""))
    return fields


class LegacyTaskAdapter:
    def __init__(self, connection: ZentaoGateway) -> None:
        self.connection = connection

    def supported(self) -> None:
        if self.connection.backend_name != BackendState.LEGACY:
            raise CommandError(
                TaskError.UNSUPPORTED_OPERATION, "Task/effort adapter requires Legacy 12.x"
            )

    async def actor(self) -> str:
        self.supported()
        actor = (await self.connection.me()).account
        if not actor:
            raise CommandError(TaskError.IDENTITY_REQUIRED, "A verified account is required")
        return actor

    async def get(self, path: str) -> JsonObject:
        self.supported()
        value = await self.connection.read(lambda backend: backend.raw_get(path, {}))
        if not isinstance(value, dict):
            raise ApiError("Expected a vendor JSON object")
        return parse_json_object(value)

    async def post(self, path: str, fields: dict[str, str]) -> None:
        self.supported()

        async def send(backend: BackendPort) -> None:
            if not isinstance(backend, LegacySessionBackend):
                raise CommandError(TaskError.UNSUPPORTED_OPERATION, "Legacy adapter unavailable")
            response = await backend.http.post(
                path,
                params=backend.session_params(),
                content=utf8_form(fields),
                headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
            )
            raise_http(response)
            # Legacy recordEstimate/editEstimate return script locators. Never interpret
            # them as success: service always reads authoritative records afterward.
            if response.headers.get(CONTENT_TYPE_HEADER, "").startswith(JSON_MEDIA_TYPE):
                result = decode_json(response)
                if isinstance(result, dict) and result.get("status") == "failed":
                    raise ApiError("Vendor rejected mutation")

        await self.connection.write(send)

    async def snapshot(self, task_id: int) -> TaskPrecondition:
        document = await self.get(f"task-view-{task_id}.json")
        value = document.get(_TASK_KEY)
        if not isinstance(value, dict):
            raise ApiError("Task response is absent or target mismatched")
        task = task_model(value)
        if task.id != task_id:
            raise ApiError("Task response is absent or target mismatched")
        raw_actions = document.get(_ACTIONS_KEY) or {}
        return TaskPrecondition(
            task=task,
            form=form_fields(value),
            multiple=bool(value.get("team") or document.get("team")),
            actions=tuple(action_model(row) for row in rows(raw_actions)),
        )

    async def list(self, project_id: int, limit: int = DEFAULT_TASK_LIMIT) -> list[Task]:
        if not 1 <= limit <= MAX_TASKS_PER_PROJECT or project_id < 1:
            raise CommandError(
                TaskError.INVALID_QUERY, "Positive project and limit 1..10000 required"
            )
        result: list[Task] = []
        seen: set[int] = set()
        for page in range(1, MAX_TASKS_PER_PROJECT // TASK_PAGE_SIZE + 2):
            value = await self.get(
                f"project-task-{project_id}-all-0-id_asc-0-{TASK_PAGE_SIZE}-{page}.json"
            )
            batch = rows(value.get("tasks"))
            for raw in batch:
                task = task_model(raw)
                if task.project_id != project_id:
                    raise CommandError(
                        TaskError.PROJECT_MISMATCH,
                        "Task response contains a different project",
                    )
                if task.id in seen:
                    raise CommandError(TaskError.PAGINATION_STALLED, "Server repeated task records")
                seen.add(task.id)
                result.append(task)
                if len(result) == limit:
                    return result
            if len(batch) < TASK_PAGE_SIZE:
                return result
        raise CommandError(TaskError.READ_LIMIT_EXCEEDED, "Task pagination exceeds bound")

    async def edit(self, task_id: int, before: TaskPrecondition, edit: TaskEdit) -> None:
        """v1 edit transport: plan-time form plus the unchanged field subset."""
        fields = dict(before.form)
        for field, vendor in _LEGACY_EDIT_FIELDS.items():
            value = getattr(edit, field.key)
            if value is not None:
                fields[vendor.value] = str(value)
        await self.post(TaskWriteAction.EDIT.route(task_id), fields)

    async def submit_task_form(
        self,
        task_id: int,
        action: TaskWriteAction,
        fields: Mapping[str, str],
        comment: str,
    ) -> None:
        """Post one declared form: current server values, action defaults, changes."""
        spec = action_spec(action)
        before = await self.snapshot(task_id)
        payload = {
            key.value: before.form[key.value]
            for key in spec.form_fields
            if key.value in before.form
        }
        payload.update({key.value: value for key, value in spec.fixed_fields.items()})
        payload.update(fields)
        if comment:
            payload[TaskVendorField.COMMENT.value] = comment
        await self.post(action.route(task_id), payload)
