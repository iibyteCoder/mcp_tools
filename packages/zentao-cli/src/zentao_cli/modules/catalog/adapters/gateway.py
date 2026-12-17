from __future__ import annotations

from collections.abc import Mapping

from pydantic import JsonValue

from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain.json import parse_json_object
from zentao_cli.modules.catalog.adapters.legacy import LegacyCatalogAdapter
from zentao_cli.modules.catalog.adapters.rest import RestCatalogAdapter
from zentao_cli.modules.catalog.builds import BuildQuery, BuildReference
from zentao_cli.modules.catalog.models import ProductSummary, ProjectSummary
from zentao_cli.platform.vendor import AdapterBinding, integer, records, resource_adapter


def _catalog_records(value: JsonValue) -> list[Mapping[str, object]]:
    if isinstance(value, dict):
        result: list[Mapping[str, object]] = []
        for item_id, item in value.items():
            if isinstance(item, dict):
                result.append({"id": item_id, **item})
            else:
                result.append({"id": item_id, "name": item})
        return result
    return records(value)


class CatalogGateway:
    def __init__(self, connection: ZentaoGateway) -> None:
        self.connection = connection

    async def projects(self) -> tuple[ProjectSummary, ...]:
        data = parse_json_object(
            await self.connection.read(lambda backend: _adapter(backend).projects())
        )
        result: list[ProjectSummary] = []
        for raw in _catalog_records(data.get("projects", data.get("data", []))):
            item_id = integer(raw.get("id"))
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
            await self.connection.read(lambda backend: _adapter(backend).products())
        )
        result: list[ProductSummary] = []
        for raw in _catalog_records(data.get("products", data.get("data", []))):
            item_id = integer(raw.get("id"))
            if item_id is not None:
                result.append(
                    ProductSummary(
                        id=item_id,
                        name=str(raw.get("name") or raw.get("title") or ""),
                        status=str(raw.get("status") or "") or None,
                        line=integer(raw.get("line")),
                    )
                )
        return tuple(result)

    async def builds(self, query: BuildQuery) -> tuple[BuildReference, ...]:
        data = parse_json_object(
            await self.connection.read(
                lambda backend: _adapter(backend).builds(query.project_id, query.product_id)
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
                    project_id=integer(raw.get("project") or raw.get("project_id"))
                    or query.project_id,
                    product_id=integer(raw.get("product") or raw.get("product_id"))
                    or query.product_id,
                )
            )
        return tuple(result)


_CATALOG_ADAPTERS: AdapterBinding[
    LegacySessionBackend, RestV1Backend, LegacyCatalogAdapter | RestCatalogAdapter
] = AdapterBinding(
    legacy_backend=LegacySessionBackend,
    legacy_factory=LegacyCatalogAdapter,
    rest_backend=RestV1Backend,
    rest_factory=RestCatalogAdapter,
)


def _adapter(backend: BackendPort) -> LegacyCatalogAdapter | RestCatalogAdapter:
    return resource_adapter(backend, _CATALOG_ADAPTERS)
