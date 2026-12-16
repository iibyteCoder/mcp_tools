"""ZenTao REST v1 adapter."""

from __future__ import annotations

from zentao_cli.adapters.http import JsonObject
from zentao_cli.adapters.ports import RestSessionPort
from zentao_cli.domain import (
    BackendState,
    CommandError,
)
from zentao_cli.domain.errors import ErrorCode


class RestCatalogAdapter:
    name = BackendState.REST_V1

    def __init__(self, session: RestSessionPort) -> None:
        self.session = session

    async def projects(self) -> JsonObject:
        return await self.session.get_object("api.php/v1/projects")

    async def products(self) -> JsonObject:
        return await self.session.get_object("api.php/v1/products")

    async def builds(self, project_id: int | None, product_id: int | None) -> JsonObject:
        if project_id is not None:
            return await self.session.get_object(f"api.php/v1/projects/{project_id}/builds")
        if product_id is not None:
            return await self.session.get_object(f"api.php/v1/products/{product_id}/builds")
        raise CommandError(ErrorCode.BUILD_SCOPE_REQUIRED, "版本目录需要项目或产品范围")
