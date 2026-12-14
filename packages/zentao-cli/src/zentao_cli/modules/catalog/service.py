"""Project, product and build catalog queries."""

from __future__ import annotations

from typing import Protocol

from zentao_cli.modules.catalog.builds import BuildQuery, BuildReference
from zentao_cli.modules.catalog.models import ProductSummary, ProjectSummary


class CatalogPort(Protocol):
    async def projects(self) -> tuple[ProjectSummary, ...]: ...
    async def products(self) -> tuple[ProductSummary, ...]: ...
    async def builds(self, query: BuildQuery) -> tuple[BuildReference, ...]: ...


class CatalogService:
    def __init__(self, gateway: CatalogPort) -> None:
        self._gateway = gateway

    async def projects(self, search: str | None = None) -> tuple[ProjectSummary, ...]:
        items = await self._gateway.projects()
        if search:
            needle = search.casefold()
            items = tuple(
                item
                for item in items
                if needle in item.name.casefold() or needle in (item.code or "").casefold()
            )
        return items

    async def products(self, search: str | None = None) -> tuple[ProductSummary, ...]:
        items = await self._gateway.products()
        if search:
            items = tuple(item for item in items if search.casefold() in item.name.casefold())
        return items

    async def builds(self, query: BuildQuery) -> tuple[BuildReference, ...]:
        items = await self._gateway.builds(query)
        if query.search:
            needle = query.search.casefold()
            items = tuple(
                item
                for item in items
                if needle in item.name.casefold() or needle in item.id.casefold()
            )
        return items
