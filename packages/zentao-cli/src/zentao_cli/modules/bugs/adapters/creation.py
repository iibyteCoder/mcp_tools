"""Read-only mapping of the vendor Bug creation form into domain options."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from zentao_cli.adapters.http import (
    JsonObject,
    decode_json,
    decode_legacy_envelope,
    raise_http,
)
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort, LegacySessionPort
from zentao_cli.domain import ApiError, CommandError
from zentao_cli.modules.bugs.adapters.content import select_options
from zentao_cli.modules.bugs.constants import (
    BUG_ASSIGNEES_BY_PRODUCT_ROUTE,
    BUG_ASSIGNEES_BY_PROJECT_ROUTE,
    BUG_FORM_OPTIONS_ROUTE,
    MAX_ASSIGNABLE_PEOPLE,
    MAX_FORM_OPTIONS,
)
from zentao_cli.modules.bugs.creation import capped
from zentao_cli.modules.bugs.creation_models import (
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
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


class LegacyBugCreationAdapter:
    """Read the creation form from the ZenTao 12.x Legacy session."""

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


def creation_adapter(backend: BackendPort) -> LegacyBugCreationAdapter:
    if isinstance(backend, LegacySessionBackend):
        return LegacyBugCreationAdapter(backend)
    raise CommandError(
        OperationError.CAPABILITY_UNAVAILABLE,
        "当前后端不支持 Bug 创建表单选项发现",
        details={"backend": backend.name},
    )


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
    "creation_adapter",
]
