"""ZenTao 12.x Legacy Session adapter."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from zentao_cli.adapters.http import (
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    HttpBackend,
    decode_json,
    decode_legacy_envelope,
    raise_http,
    utf8_form,
)
from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    BackendCapabilities,
    BackendState,
    DownloadResult,
)
from zentao_cli.domain.json import JsonObject


class LegacySessionBackend(HttpBackend):
    name = BackendState.LEGACY
    capabilities = BackendCapabilities(
        identity=True,
        catalog=True,
        bug_read=True,
        file_read=True,
        bug_workflow=True,
        raw_read=True,
        build_catalog=True,
    )

    def __init__(self, http: Any) -> None:
        super().__init__(http)
        self.session_id: str | None = None
        self.session_name = "zentaosid"

    def session_params(self, extra: Mapping[str, str] | None = None) -> dict[str, str]:
        params = dict(extra or {})
        if self.session_id:
            params[self.session_name] = self.session_id
        return params

    async def authenticate(self, account: str, password: str) -> None:
        session = decode_legacy_envelope(await self.http.get("api-getsessionid.json"))
        session_id = str(session.get("sessionID") or "")
        session_name = str(session.get("sessionName") or "zentaosid")
        if not session_id:
            raise AuthenticationError("禅道没有返回 Session ID")
        response = await self.http.post(
            "user-login.json",
            params={session_name: session_id},
            content=utf8_form({"account": account, "password": password, "keepLogin": "0"}),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response, authenticating=True)
        payload = decode_json(response, authenticating=True)
        if not isinstance(payload, dict) or payload.get("status") != "success":
            reason = payload.get("reason") if isinstance(payload, dict) else None
            raise AuthenticationError(str(reason or "禅道登录失败"))
        self.session_id = session_id
        self.session_name = session_name
        self.http.cookies.set(session_name, session_id, path="/")

    def resume_session(self, session_name: str, session_id: str) -> None:
        self.session_name = session_name
        self.session_id = session_id
        self.http.cookies.set(session_name, session_id, path="/")

    def session_material(self) -> tuple[str, str]:
        if not self.session_id:
            raise AuthenticationError("禅道 Session 尚未建立")
        return self.session_name, self.session_id

    async def profile(self) -> JsonObject:
        return decode_legacy_envelope(
            await self.http.get("my-profile.json", params=self.session_params())
        )

    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult:
        safe_extension = re.sub(r"[^a-zA-Z0-9]", "", extension)
        if not safe_extension:
            raise ApiError("文件扩展名必须包含字母或数字")
        return await self.stream_file(f"file-read-{file_id}.{safe_extension}", destination)

    async def raw_get(self, path: str, params: Mapping[str, str]) -> Any:
        response = await self.http.get(path.lstrip("/"), params=self.session_params(params))
        raise_http(response)
        payload = decode_json(response)
        if isinstance(payload, dict) and {"status", "data"}.issubset(payload):
            return decode_legacy_envelope(response)
        return payload


__all__ = ["LegacySessionBackend"]
