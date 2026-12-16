"""ZenTao 12.x Legacy Session adapter."""

from __future__ import annotations

from zentao_cli.adapters.http import decode_legacy_envelope
from zentao_cli.adapters.ports import LegacySessionPort
from zentao_cli.domain import (
    CommandError,
)
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject


class LegacyCatalogAdapter:
    def __init__(self, session: LegacySessionPort) -> None:
        self.session = session

    async def projects(self) -> JsonObject:
        return decode_legacy_envelope(
            await self.session.http.get("project-all.json", params=self.session.session_params())
        )

    async def products(self) -> JsonObject:
        return decode_legacy_envelope(
            await self.session.http.get("product-all.json", params=self.session.session_params())
        )

    async def builds(self, project_id: int | None, product_id: int | None) -> JsonObject:
        if project_id is not None:
            path = f"project-build-{project_id}.json"
        elif product_id is not None:
            path = f"build-browse-{product_id}-all-all.json"
        else:
            raise CommandError(ErrorCode.BUILD_SCOPE_REQUIRED, "版本目录需要项目或产品范围")
        return decode_legacy_envelope(
            await self.session.http.get(path, params=self.session.session_params())
        )
