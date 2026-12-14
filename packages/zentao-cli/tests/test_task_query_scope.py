import httpx
import pytest

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.domain import CommandError, Profile
from zentao_cli.modules.tasks.adapters import LegacyTaskAdapter


async def test_task_list_rejects_records_outside_requested_project() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/project-task-3-all-0-id_asc-0-100-1.json"
        return httpx.Response(
            200,
            json={"tasks": [{"id": 7, "project": 4, "name": "Other", "status": "doing"}]},
        )

    gateway = ZentaoGateway(
        Profile(base_url="https://fixture", account="alice", backend="legacy"),
        None,
        transport=httpx.MockTransport(respond),
    )
    gateway.backend = LegacySessionBackend(gateway.http)
    try:
        with pytest.raises(CommandError) as error:
            await LegacyTaskAdapter(gateway).list(3)
        assert error.value.code == "TASK_PROJECT_MISMATCH"
    finally:
        await gateway.close()
