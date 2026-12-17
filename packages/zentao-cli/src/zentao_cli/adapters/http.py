"""Shared async HTTP and safe vendor-envelope handling."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import cast
from urllib.parse import urlencode

import httpx
from pydantic import JsonValue

from zentao_cli.adapters.files import replace_with_retry
from zentao_cli.domain import ApiError, AuthenticationError, DownloadResult, SessionExpiredError
from zentao_cli.domain.json import JsonObject

DOWNLOAD_CHUNK_SIZE = 256 * 1024
CONTENT_TYPE_HEADER = "Content-Type"
FORM_CONTENT_TYPE = "application/x-www-form-urlencoded; charset=UTF-8"
JSON_MEDIA_TYPE = "application/json"
_AUTHENTICATION_REASONS = (
    "login required",
    "not logged in",
    "session expired",
    "please login",
    "请先登录",
    "尚未登录",
    "未登录",
    "登录超时",
)


def _is_authentication_reason(value: object) -> bool:
    reason = str(value or "").casefold()
    return any(marker in reason for marker in _AUTHENTICATION_REASONS)


def _has_login_locator(payload: object) -> bool:
    if not isinstance(payload, Mapping):
        return False
    data = payload.get("data")
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError:
            return False
    if not isinstance(data, Mapping):
        return False
    return "user-login" in str(data.get("locate") or "").casefold()


def _looks_like_login_response(response: httpx.Response) -> bool:
    location = response.headers.get("location", "").casefold()
    if "user-login" in location:
        return True
    try:
        request_path = response.request.url.path
    except RuntimeError:
        request_path = None
    if request_path is not None and (
        "user-login" in response.url.path.casefold() and request_path != response.url.path
    ):
        return True
    try:
        sample = response.text[:4096].casefold()
    except httpx.ResponseNotRead:
        return False
    try:
        payload = json.loads(response.content)
    except (json.JSONDecodeError, UnicodeDecodeError):
        payload = None
    if _has_login_locator(payload):
        return True
    return "user-login" in sample and "password" in sample


def _raise_authentication_failure(
    response: httpx.Response, *, authenticating: bool = False
) -> None:
    if response.status_code != 401 and not _looks_like_login_response(response):
        return
    if authenticating:
        raise AuthenticationError("禅道登录失败")
    raise SessionExpiredError("禅道身份已过期，请先运行 auth check；必要时重新执行 auth store")


def decode_json(response: httpx.Response, *, authenticating: bool = False) -> JsonValue:
    _raise_authentication_failure(response, authenticating=authenticating)
    # The decoded value is a JSON value by construction; the annotation keeps the
    # untyped `json.loads` result from leaking into every caller.
    payload: JsonValue
    try:
        payload = cast(JsonValue, json.loads(response.content))
    except UnicodeDecodeError as utf8_error:
        payload = None
        encodings = (response.encoding, "gb18030")
        for encoding in dict.fromkeys(item for item in encodings if item):
            try:
                payload = cast(JsonValue, json.loads(response.content.decode(encoding)))
            except (json.JSONDecodeError, UnicodeDecodeError, LookupError):
                continue
            break
        if payload is None:
            sample = response.text[:200].replace("\n", " ")
            raise ApiError(f"{safe_url(response)} 没有返回 JSON：{sample}") from utf8_error
    except json.JSONDecodeError as error:
        sample = response.text[:200].replace("\n", " ")
        raise ApiError(f"{safe_url(response)} 没有返回 JSON：{sample}") from error
    if _has_login_locator(payload):
        if authenticating:
            raise AuthenticationError("禅道登录失败")
        raise SessionExpiredError("禅道身份已过期，请先运行 auth check；必要时重新执行 auth store")
    if isinstance(payload, dict) and payload.get("status") != "success":
        reason = payload.get("reason") or payload.get("message")
        if _is_authentication_reason(reason):
            if authenticating:
                raise AuthenticationError("禅道登录失败")
            raise SessionExpiredError(
                "禅道身份已过期，请先运行 auth check；必要时重新执行 auth store"
            )
    return payload


def safe_url(response: httpx.Response) -> str:
    return str(response.url.copy_with(query=None))


def raise_http(response: httpx.Response, *, authenticating: bool = False) -> None:
    _raise_authentication_failure(response, authenticating=authenticating)
    if response.is_error:
        raise ApiError(f"{safe_url(response)} 返回 HTTP {response.status_code}")


def decode_legacy_envelope(response: httpx.Response) -> JsonObject:
    raise_http(response)
    envelope = decode_json(response)
    if not isinstance(envelope, dict):
        raise ApiError("旧版禅道响应必须是 JSON 对象")
    if envelope.get("status") != "success":
        reason = envelope.get("reason") or envelope.get("message") or "未知错误"
        if _is_authentication_reason(reason):
            raise SessionExpiredError(
                "禅道身份已过期，请先运行 auth check；必要时重新执行 auth store"
            )
        raise ApiError(f"禅道请求失败：{reason}")
    data = envelope.get("data", {})
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except json.JSONDecodeError as error:
            raise ApiError("旧版禅道 data 字段不是有效 JSON") from error
    if not isinstance(data, dict):
        raise ApiError("旧版禅道 data 字段必须是对象")
    return data


class HttpBackend:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self.http = http

    async def stream_file(self, path: str, destination: Path) -> DownloadResult:
        destination = destination.expanduser().resolve()
        destination.parent.mkdir(parents=True, exist_ok=True)
        temporary = destination.with_name(f".{destination.name}.part")
        size = 0
        try:
            async with self.http.stream("GET", path, follow_redirects=True) as response:
                raise_http(response)
                content_type = response.headers.get("content-type", "application/octet-stream")
                with temporary.open("wb") as stream:
                    async for chunk in response.aiter_bytes(chunk_size=DOWNLOAD_CHUNK_SIZE):
                        stream.write(chunk)
                        size += len(chunk)
            if size == 0:
                raise ApiError(f"禅道返回了空文件：{path}")
            replace_with_retry(temporary, destination)
            return DownloadResult(path=destination, size=size, content_type=content_type)
        finally:
            temporary.unlink(missing_ok=True)


__all__ = [
    "CONTENT_TYPE_HEADER",
    "FORM_CONTENT_TYPE",
    "HttpBackend",
    "JSON_MEDIA_TYPE",
    "decode_json",
    "decode_legacy_envelope",
    "raise_http",
    "safe_url",
    "utf8_form",
]


def utf8_form(fields: Mapping[str, str] | Sequence[tuple[str, str]]) -> bytes:
    """Encode form fields once, without relying on httpx' own guess for `data`."""

    return urlencode(fields, encoding="utf-8", errors="strict").encode("ascii")
