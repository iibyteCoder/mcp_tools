"""Read-only mapping of the vendor Bug creation form into domain options."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any, Final, cast

from pydantic import JsonValue

from zentao_cli.adapters.http import (
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    decode_json,
    decode_legacy_envelope,
    raise_http,
    utf8_form,
)
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort, LegacySessionPort
from zentao_cli.domain import ApiError, CommandError
from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.adapters.content import (
    image_paragraphs,
    select_options,
    web_root,
)
from zentao_cli.modules.bugs.constants import (
    BUG_ASSIGNEES_BY_PRODUCT_ROUTE,
    BUG_ASSIGNEES_BY_PROJECT_ROUTE,
    BUG_CREATE_FORM_FIELDS,
    BUG_CREATE_MULTI_FIELDS,
    BUG_CREATE_ROUTE,
    BUG_FORM_OPTIONS_ROUTE,
    MAX_ASSIGNABLE_PEOPLE,
    MAX_FORM_OPTIONS,
)
from zentao_cli.modules.bugs.creation_models import (
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.creation_policy import capped
from zentao_cli.modules.bugs.enums import BugCreateError
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import OperationError

_MODULES_FIELD: Final = "modules"
# The vendor names the Bug type list "categories"; the domain calls it types.
_CATEGORIES_FIELD: Final = "categories"
_TYPES_FIELD: Final = "types"
_VERSIONS_FIELD: Final = "versions"
_SEVERITIES_FIELD: Final = "severities"
_PRIORITIES_FIELD: Final = "priorities"
_SORT_PREFIX_LENGTH: Final = 2
_BUILD_SELECT: Final = re.compile(
    r"<select[^>]*name=['\"]openedBuild\[\]['\"][^>]*>(.*?)</select>", re.IGNORECASE | re.DOTALL
)


class LegacyBugCreationAdapter:
    """Read the creation form and post one Bug from the ZenTao 12.x session."""

    def __init__(self, session: LegacySessionPort) -> None:
        self.session = session

    async def form_options(self, product_id: int, project_id: int) -> JsonObject:
        route = BUG_FORM_OPTIONS_ROUTE.format(product_id=product_id, project_id=project_id)
        response = await self.session.http.get(route, params=self.session.session_params())
        raise_http(response)
        payload = decode_json(response)
        if not isinstance(payload, dict):
            raise ApiError("Bug 表单选项响应必须是 JSON 对象")
        # This endpoint answers with a bare object on 12.4.2 and with the
        # legacy status/data envelope on other builds; accept both.
        if "status" in payload:
            return decode_legacy_envelope(response)
        return payload

    async def assignables_html(self, product_id: int, project_id: int) -> str:
        route = (
            BUG_ASSIGNEES_BY_PROJECT_ROUTE.format(project_id=project_id)
            if project_id > 0
            else BUG_ASSIGNEES_BY_PRODUCT_ROUTE.format(product_id=product_id)
        )
        response = await self.session.http.get(route, params=self.session.session_params())
        raise_http(response)
        return response.text

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        """Return the `openedBuild[]` values the real creation page offers."""

        response = await self.session.http.get(
            create_route(product_id, branch, module_id, project_id),
            params=self.session.session_params(),
        )
        raise_http(response)
        matched = _BUILD_SELECT.search(response.text)
        if matched is None:
            return ()
        return tuple(option.value for option in select_options(matched.group(1)))

    async def create_bug(self, payload: JsonObject) -> JsonObject:
        product_id, branch, module_id, project_id = _route_context(payload)
        root = web_root(self.session.http.base_url.path)
        response = await self.session.http.post(
            create_route(product_id, branch, module_id, project_id),
            params=self.session.session_params(),
            content=_form_body(payload, root),
            headers={CONTENT_TYPE_HEADER: FORM_CONTENT_TYPE},
        )
        raise_http(response)
        return parse_create_response(decode_json(response))


def creation_adapter(backend: BackendPort) -> LegacyBugCreationAdapter:
    if isinstance(backend, LegacySessionBackend):
        return LegacyBugCreationAdapter(backend)
    raise CommandError(
        OperationError.CAPABILITY_UNAVAILABLE,
        "当前后端不支持 Bug 创建表单选项发现",
        details={"backend": backend.name},
    )


def create_route(product_id: int, branch: str, module_id: int, project_id: int) -> str:
    """The probe-confirmed creation route; the page form posts back to itself."""

    return BUG_CREATE_ROUTE.format(
        product_id=product_id, branch=branch, module_id=module_id, project_id=project_id
    )


def _route_context(payload: JsonObject) -> tuple[int, str, int, int]:
    try:
        return (
            int(str(payload["product"])),
            str(payload.get("branch") or ""),
            int(str(payload.get("module") or "0")),
            int(str(payload.get("project") or "0")),
        )
    except (KeyError, TypeError, ValueError) as error:
        raise CommandError(
            BugCreateError.INVALID_DRAFT, "创建计划缺少有效的产品/模块/项目身份"
        ) from error


def _form_body(payload: JsonObject, root: str) -> bytes:
    """Serialize exactly the whitelisted form fields, in the vendor's order.

    The steps rich text is the frozen plan value plus one image paragraph per
    uploaded file, matching the wire format the comment path already posts.
    """

    images = _image_ids(payload)
    pairs: list[tuple[str, str]] = []
    for field in BUG_CREATE_FORM_FIELDS:
        if field == "steps":
            value: Any = f"{payload.get('steps') or ''}{image_paragraphs(images, root)}"
        else:
            value = payload.get(field)
        if value is None:
            continue
        text = str(value)
        if text == "" and field in {"assignedTo", "keywords", "deadline", "uid"}:
            continue
        pairs.append((field, text))
    for field, wire_name in BUG_CREATE_MULTI_FIELDS:
        values = cast(Sequence[JsonValue], payload.get(field) or ())
        for item in values:
            pairs.append((wire_name, str(item)))
    return utf8_form(pairs)


def _image_ids(payload: JsonObject) -> tuple[int, ...]:
    values = cast(Sequence[JsonValue], payload.get("images") or ())
    try:
        return tuple(int(str(item)) for item in values)
    except (TypeError, ValueError) as error:
        raise CommandError(BugCreateError.INVALID_DRAFT, "创建计划包含无效的附件 ID") from error


def parse_create_response(payload: Any) -> JsonObject:
    """Accept both vendor success shapes and refuse an explicit server rejection."""

    if not isinstance(payload, dict):
        raise ApiError(BugCreateError.RESPONSE_INVALID, "创建 Bug 响应必须是 JSON 对象")
    for key in ("status", "result"):
        value = payload.get(key)
        if value is not None and str(value).casefold() != "success":
            reason = payload.get("reason") or payload.get("message") or "未知原因"
            raise ApiError(f"创建 Bug 被服务端拒绝：{reason}")
    return payload


def build_form_options(data: Mapping[str, Any]) -> BugFormOptions:
    modules, modules_cut = capped(_modules(data.get(_MODULES_FIELD)), MAX_FORM_OPTIONS)
    types, types_cut = capped(_options(data.get(_CATEGORIES_FIELD)), MAX_FORM_OPTIONS)
    versions, versions_cut = capped(_options(data.get(_VERSIONS_FIELD)), MAX_FORM_OPTIONS)
    severities, severities_cut = capped(_options(data.get(_SEVERITIES_FIELD)), MAX_FORM_OPTIONS)
    priorities, priorities_cut = capped(_options(data.get(_PRIORITIES_FIELD)), MAX_FORM_OPTIONS)
    truncated = tuple(
        name
        for name, cut in (
            (_MODULES_FIELD, modules_cut),
            (_TYPES_FIELD, types_cut),
            (_VERSIONS_FIELD, versions_cut),
            (_SEVERITIES_FIELD, severities_cut),
            (_PRIORITIES_FIELD, priorities_cut),
        )
        if cut
    )
    return BugFormOptions(
        modules=modules,
        types=types,
        versions=versions,
        severities=severities,
        priorities=priorities,
        truncated=truncated,
    )


def build_assignables(content: str) -> tuple[PersonReference, ...]:
    people, _ = capped(
        [
            PersonReference(account=option.value, name=_display_name(option.label))
            for option in select_options(content)
        ],
        MAX_ASSIGNABLE_PEOPLE,
    )
    return people


def _modules(value: Any) -> list[BugModuleOption]:
    if not isinstance(value, Mapping):
        return []
    modules: list[BugModuleOption] = []
    for identifier, name in value.items():
        text = "" if name is None else str(name)
        try:
            module_id = int(identifier)
        except (TypeError, ValueError):
            continue
        if module_id < 0 or not text:
            continue
        modules.append(BugModuleOption(id=module_id, name=text))
    return modules


def _options(value: Any) -> list[FormOption]:
    """Accept both vendor shapes: an id/label object or a bare list of values."""

    pairs: list[tuple[Any, Any]] = []
    if isinstance(value, Mapping):
        pairs = list(value.items())
    elif isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        pairs = [(item, item) for item in value]
    options: list[FormOption] = []
    for raw_value, raw_label in pairs:
        option_value = "" if raw_value is None else str(raw_value)
        label = option_value if raw_label is None else str(raw_label)
        # The empty value is the form placeholder, never an offered option.
        if not option_value:
            continue
        options.append(FormOption(value=option_value, label=label or option_value))
    return options


def _display_name(label: str) -> str:
    """Drop the vendor sort prefix (`C:陈薇`) so names match Bug details."""

    if len(label) > _SORT_PREFIX_LENGTH and label[1] == ":" and label[0].isascii():
        return label[_SORT_PREFIX_LENGTH:]
    return label


__all__ = [
    "LegacyBugCreationAdapter",
    "build_assignables",
    "build_form_options",
    "create_route",
    "creation_adapter",
    "parse_create_response",
]
