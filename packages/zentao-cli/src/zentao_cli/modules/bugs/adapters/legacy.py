"""ZenTao 12.x Legacy Session adapter."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from zentao_cli.adapters.http import (
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    JSON_MEDIA_TYPE,
    decode_json,
    decode_legacy_envelope,
    raise_http,
    utf8_form,
)
from zentao_cli.adapters.ports import LegacySessionPort
from zentao_cli.domain import (
    ApiError,
    CommandError,
)
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.adapters.content import (
    render_html_with_images,
    web_root,
)
from zentao_cli.modules.bugs.constants import EVIDENCE_EXTENSION, MAX_EVIDENCE_BYTES, PNG_SIGNATURE
from zentao_cli.modules.bugs.enums import BugAssignmentError, BugVendorField
from zentao_cli.modules.bugs.evidence_files import UPLOAD_SIZE_TEXT
from zentao_cli.modules.bugs.models import BugQuery, BugScope


class LegacyBugAdapter:
    def __init__(self, session: LegacySessionPort) -> None:
        self.session = session

    async def bug_page(self, query: BugQuery, target_id: int | None, page: int) -> JsonObject:
        match query.scope:
            case BugScope.MINE:
                path = f"my-bug-assignedTo-{query.order_by}-0-{query.page_size}-{page}.json"
            case BugScope.PRODUCT:
                path = (
                    f"bug-browse-{target_id}-0-all-0-{query.order_by}-0-"
                    f"{query.page_size}-{page}.json"
                )
            case BugScope.PROJECT:
                path = (
                    f"project-bug-{target_id}-{query.order_by}-0-all-0-0-"
                    f"{query.page_size}-{page}.json"
                )
        return decode_legacy_envelope(
            await self.session.http.get(path, params=self.session.session_params())
        )

    async def bug(self, bug_id: int) -> JsonObject:
        return decode_legacy_envelope(
            await self.session.http.get(
                f"bug-view-{bug_id}.json", params=self.session.session_params()
            )
        )

    async def resolve_bug(self, bug_id: int, payload: Mapping[str, str]) -> JsonObject:
        allowed = {
            "resolution",
            "resolvedBuild",
            "duplicateBug",
            BugVendorField.ASSIGNED_TO.value,
            "comment",
        }
        unexpected = sorted(set(payload) - allowed)
        if unexpected:
            raise CommandError(
                ErrorCode.WRITE_FIELD_NOT_ALLOWED,
                "解决请求包含非白名单字段",
                details={"fields": unexpected},
            )
        response = await self.session.http.post(
            f"bug-resolve-{bug_id}.json",
            params=self.session.session_params(),
            content=utf8_form(payload),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response)
        decoded = decode_json(response)
        if isinstance(decoded, dict) and {"status", "data"}.issubset(decoded):
            return decode_legacy_envelope(response)
        if not isinstance(decoded, dict):
            raise ApiError("解决 Bug 响应必须是 JSON 对象")
        if decoded.get("status") == "failed":
            raise ApiError(str(decoded.get("reason") or "解决 Bug 失败"))
        return decoded

    async def assign_bug(self, bug_id: int, assigned_to: str) -> JsonObject:
        if bug_id < 1 or not assigned_to or any(character.isspace() for character in assigned_to):
            raise CommandError(BugAssignmentError.INVALID_TARGET, "无效的 Bug 或负责人账号")
        response = await self.session.http.post(
            f"bug-assignTo-{bug_id}.json",
            params=self.session.session_params(),
            content=utf8_form({BugVendorField.ASSIGNED_TO.value: assigned_to}),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response)
        if response.headers.get(CONTENT_TYPE_HEADER, "").startswith(JSON_MEDIA_TYPE):
            decoded = decode_json(response)
            if isinstance(decoded, dict):
                status = decoded.get("status")
                result = decoded.get("result")
                if (status is not None and status != "success") or (
                    result is not None and result != "success"
                ):
                    reason = decoded.get("reason") or decoded.get("message") or "Bug 指派失败"
                    raise ApiError(str(reason))
        return {"accepted": True}

    async def comment_bug(
        self, bug_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> JsonObject:
        if bug_id < 1 or not re.fullmatch(r"[a-zA-Z0-9]+", uid):
            raise CommandError(ErrorCode.INVALID_COMMENT_TARGET, "无效的备注目标或图片会话标识")
        if any(file_id < 1 for file_id in images):
            raise CommandError(ErrorCode.INVALID_EVIDENCE, "无效文件 ID")
        rendered = self._render_comment(body, images)
        response = await self.session.http.post(
            f"bug-edit-{bug_id}-true.json",
            params=self.session.session_params(),
            content=utf8_form({"comment": rendered, "uid": uid}),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response)
        decoded = decode_json(response)
        if not isinstance(decoded, dict) or decoded.get("status") != "success":
            raise ApiError("追加备注请求未返回成功")
        return {"accepted": True}

    def _render_comment(self, body: str, images: tuple[int, ...]) -> str:
        return render_html_with_images(body, images, web_root(self.session.http.base_url.path))

    async def edit_comment(
        self, action_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> JsonObject:
        if action_id < 1 or not re.fullmatch(r"[a-zA-Z0-9]+", uid) or any(i < 1 for i in images):
            raise CommandError(ErrorCode.INVALID_COMMENT_TARGET, "无效的备注编辑目标")
        response = await self.session.http.post(
            f"action-editComment-{action_id}.json",
            params=self.session.session_params(),
            content=utf8_form({"lastComment": self._render_comment(body, images), "uid": uid}),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response)
        payload = decode_json(response)
        if not isinstance(payload, dict) or payload.get("result") != "success":
            raise ApiError("编辑备注未返回成功")
        return {"accepted": True}

    async def upload_image(self, name: str, content: bytes, uid: str) -> JsonObject:
        if not re.fullmatch(r"[a-zA-Z0-9]+", uid):
            raise CommandError(ErrorCode.INVALID_UPLOAD, "无效图片会话标识")
        if not content.startswith(PNG_SIGNATURE) or len(content) > MAX_EVIDENCE_BYTES:
            raise CommandError(ErrorCode.INVALID_UPLOAD, UPLOAD_SIZE_TEXT)
        response = await self.session.http.post(
            f"file-ajaxUpload-{uid}.json",
            params=self.session.session_params(),
            files={"imgFile": (Path(name).name, content, "image/png")},
        )
        raise_http(response)
        payload = decode_json(response)
        if not isinstance(payload, dict):
            raise ApiError("图片上传响应不是 JSON 对象")
        if payload.get("status") == "success":
            url = str(payload.get("data") or "")
        elif payload.get("error") == 0:
            url = str(payload.get("url") or "")
        else:
            raise ApiError("图片上传未返回成功")
        # Return only an ID and extension, never the vendor URL with possible credentials.
        match = re.search(r"file-read-(\d+)\.png$", urlsplit(url).path, re.I)
        if match is None:
            raise ApiError("上传响应缺少可验证的 PNG 文件 ID")
        return {"id": int(match.group(1)), "extension": EVIDENCE_EXTENSION}
