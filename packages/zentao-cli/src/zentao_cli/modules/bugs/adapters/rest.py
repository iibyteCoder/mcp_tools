"""ZenTao REST v1 adapter."""

from __future__ import annotations

from collections.abc import Mapping

from zentao_cli.adapters.http import JsonObject
from zentao_cli.adapters.ports import RestSessionPort
from zentao_cli.domain import (
    BackendState,
    CommandError,
    ConfigurationError,
)
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.modules.bugs.models import BugQuery, BugScope


class RestBugAdapter:
    name = BackendState.REST_V1

    def __init__(self, session: RestSessionPort) -> None:
        self.session = session

    async def bug_page(self, query: BugQuery, target_id: int | None, page: int) -> JsonObject:
        if query.scope is BugScope.MINE:
            raise ConfigurationError("REST v1 查询 Bug 时需要指定项目或产品范围")
        noun = "products" if query.scope is BugScope.PRODUCT else "projects"
        return await self.session.get_object(
            f"api.php/v1/{noun}/{target_id}/bugs",
            {"page": page, "limit": query.page_size},
        )

    async def bug(self, bug_id: int) -> JsonObject:
        return await self.session.get_object(f"api.php/v1/bugs/{bug_id}")

    async def resolve_bug(self, bug_id: int, payload: Mapping[str, str]) -> JsonObject:
        del bug_id, payload
        raise CommandError(
            ErrorCode.CAPABILITY_UNAVAILABLE,
            "当前 REST v1 adapter 未实现 Bug 解决能力",
            details={"capability": "bug_workflow", "backend": self.name},
        )

    async def assign_bug(self, bug_id: int, assigned_to: str) -> JsonObject:
        del bug_id, assigned_to
        raise CommandError(
            ErrorCode.CAPABILITY_UNAVAILABLE,
            "当前 REST v1 adapter 未实现 Bug 指派能力",
            details={"capability": "bug.assign", "backend": self.name},
        )

    async def comment_bug(
        self, bug_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> JsonObject:
        raise CommandError(ErrorCode.CAPABILITY_UNAVAILABLE, "REST v1 尚未实现独立备注")

    async def upload_image(self, name: str, content: bytes, uid: str) -> JsonObject:
        raise CommandError(ErrorCode.CAPABILITY_UNAVAILABLE, "REST v1 尚未实现证据图片上传")

    async def edit_comment(
        self, action_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> JsonObject:
        raise CommandError(ErrorCode.CAPABILITY_UNAVAILABLE, "REST v1 尚未实现备注编辑")
