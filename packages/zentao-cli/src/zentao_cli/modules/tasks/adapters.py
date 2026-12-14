"""ZenTao OSS 12.4.2 task contracts (upstream 93581b34).

Source: https://github.com/easysoft/zentaopms/tree/93581b34b4edd3d42ab509cb401b946e562afcac/module/task
Task edit is a full form: preserve server defaults and reject multiple-person tasks.
"""

from urllib.parse import urlencode

from pydantic import JsonValue

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.http import decode_json, raise_http
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.domain import ApiError, BackendName, CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object

from .enums import TaskError
from .limits import DEFAULT_TASK_LIMIT, MAX_TASKS_PER_PROJECT, TASK_PAGE_SIZE
from .models import Task, TaskEdit, TaskPrecondition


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


class LegacyTaskAdapter:
    def __init__(self, connection: ZentaoGateway) -> None:
        self.connection = connection

    def supported(self) -> None:
        if self.connection.backend_name != BackendName.LEGACY:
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
                content=urlencode(fields).encode("utf-8"),
                headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8"},
            )
            raise_http(response)
            # Legacy recordEstimate/editEstimate return script locators. Never interpret
            # them as success: service always reads authoritative records afterward.
            if response.headers.get("content-type", "").startswith("application/json"):
                result = decode_json(response)
                if isinstance(result, dict) and result.get("status") == "failed":
                    raise ApiError("Vendor rejected mutation")

        await self.connection.write(send)

    async def snapshot(self, task_id: int) -> TaskPrecondition:
        document = await self.get(f"task-view-{task_id}.json")
        value = document.get("task")
        if not isinstance(value, dict):
            raise ApiError("Task response is absent or target mismatched")
        task = task_model(value)
        if task.id != task_id:
            raise ApiError("Task response is absent or target mismatched")
        defaults = {
            "module": "0",
            "story": "0",
            "parent": "0",
            "type": "devel",
            "pri": "3",
            "estStarted": "0000-00-00",
            "deadline": "0000-00-00",
        }
        names = (
            "name",
            "project",
            "module",
            "story",
            "parent",
            "type",
            "pri",
            "status",
            "assignedTo",
            "estimate",
            "consumed",
            "left",
            "estStarted",
            "deadline",
            "lastEditedDate",
        )
        fields = {key: str(value.get(key, defaults.get(key, ""))) for key in names}
        return TaskPrecondition(
            task=task,
            form=fields,
            multiple=bool(value.get("team") or document.get("team")),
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
        fields = dict(before.form)
        names = {"assigned_to": "assignedTo", "remaining": "left", "description": "desc"}
        for name, value in edit.model_dump(mode="json", exclude_none=True).items():
            fields[names.get(name, name)] = str(value)
        await self.post(f"task-edit-{task_id}.json", fields)
