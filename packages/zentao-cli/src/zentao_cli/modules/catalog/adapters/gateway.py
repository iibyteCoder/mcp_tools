from __future__ import annotations

from pydantic import JsonValue

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain import ConfigurationError
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.catalog.adapters.legacy import LegacyCatalogAdapter
from zentao_cli.modules.catalog.adapters.rest import RestCatalogAdapter
from zentao_cli.modules.catalog.builds import BuildQuery, BuildReference
from zentao_cli.modules.catalog.models import ProductSummary, ProjectSummary
from zentao_cli.platform.operations.messages import UNSUPPORTED_BACKEND


def _records(value: JsonValue) -> list[JsonObject]:
    if isinstance(value, dict):
        value = list(value.values())
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _catalog_records(value: JsonValue) -> list[JsonObject]:
    if isinstance(value, dict):
        result: list[JsonObject] = []
        for item_id, item in value.items():
            if isinstance(item, dict):
                result.append({"id": item_id, **item})
            else:
                result.append({"id": item_id, "name": item})
        return result
    return _records(value)


def _integer(value: JsonValue) -> int | None:
    if not isinstance(value, (int, float, str)):
        return None
    try:
        return int(value) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


class CatalogGateway:
    def __init__(self, connection: ZentaoGateway) -> None:
        self.connection = connection

    async def projects(self) -> tuple[ProjectSummary, ...]:
        data = parse_json_object(
            await self.connection.read(lambda backend: resource_adapter(backend).projects())
        )
        result: list[ProjectSummary] = []
        for raw in _catalog_records(data.get("projects", data.get("data", []))):
            item_id = _integer(raw.get("id"))
            if item_id is not None:
                result.append(
                    ProjectSummary(
                        id=item_id,
                        name=str(raw.get("name") or raw.get("title") or ""),
                        status=str(raw.get("status") or "") or None,
                        code=str(raw.get("code") or "") or None,
                    )
                )
        return tuple(result)

    async def products(self) -> tuple[ProductSummary, ...]:
        data = parse_json_object(
            await self.connection.read(lambda backend: resource_adapter(backend).products())
        )
        result: list[ProductSummary] = []
        for raw in _catalog_records(data.get("products", data.get("data", []))):
            item_id = _integer(raw.get("id"))
            if item_id is not None:
                result.append(
                    ProductSummary(
                        id=item_id,
                        name=str(raw.get("name") or raw.get("title") or ""),
                        status=str(raw.get("status") or "") or None,
                        line=_integer(raw.get("line")),
                    )
                )
        return tuple(result)

    async def builds(self, query: BuildQuery) -> tuple[BuildReference, ...]:
        data = parse_json_object(
            await self.connection.read(
                lambda backend: resource_adapter(backend).builds(query.project_id, query.product_id)
            )
        )
        result: list[BuildReference] = []
        for raw in _catalog_records(data.get("builds", data.get("data", []))):
            identifier = raw.get("id")
            if identifier in (None, ""):
                continue
            result.append(
                BuildReference(
                    id=str(identifier),
                    name=str(raw.get("name") or raw.get("title") or identifier),
                    project_id=_integer(raw.get("project") or raw.get("project_id"))
                    or query.project_id,
                    product_id=_integer(raw.get("product") or raw.get("product_id"))
                    or query.product_id,
                )
            )
        return tuple(result)


def resource_adapter(backend: BackendPort) -> LegacyCatalogAdapter | RestCatalogAdapter:
    if isinstance(backend, LegacySessionBackend):
        return LegacyCatalogAdapter(backend)
    if isinstance(backend, RestV1Backend):
        return RestCatalogAdapter(backend)
    raise ConfigurationError(UNSUPPORTED_BACKEND)
