"""ZenTao REST v1 adapter."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from zentao_cli.adapters.http import HttpBackend, decode_json, raise_http
from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    BackendCapabilities,
    BackendState,
    DownloadResult,
)
from zentao_cli.domain.json import JsonObject


class RestV1Backend(HttpBackend):
    name = BackendState.REST_V1
    capabilities = BackendCapabilities(
        identity=True,
        catalog=True,
        bug_read=True,
        file_read=True,
        bug_workflow=False,
        raw_read=True,
        build_catalog=True,
    )

    async def authenticate(self, account: str, password: str) -> None:
        response = await self.http.post(
            "api.php/v1/tokens", json={"account": account, "password": password}
        )
        raise_http(response, authenticating=True)
        payload = decode_json(response, authenticating=True)
        token = payload.get("token") if isinstance(payload, dict) else None
        if not token:
            message = payload.get("errmsg") if isinstance(payload, dict) else None
            raise AuthenticationError(str(message or "禅道 REST 接口没有返回 Token"))
        self.http.headers["Token"] = str(token)

    async def get_object(self, path: str, params: Mapping[str, Any] | None = None) -> JsonObject:
        response = await self.http.get(path, params=params)
        raise_http(response)
        payload = decode_json(response)
        if not isinstance(payload, dict):
            raise ApiError(f"REST 响应必须是对象：{path}")
        return payload

    async def profile(self) -> JsonObject:
        return await self.get_object("api.php/v1/user")

    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult:
        return await self.stream_file(f"file-read-{file_id}.{extension}", destination)

    async def raw_get(self, path: str, params: Mapping[str, str]) -> Any:
        response = await self.http.get(path.lstrip("/"), params=params)
        raise_http(response)
        return decode_json(response)


__all__ = ["RestV1Backend"]
