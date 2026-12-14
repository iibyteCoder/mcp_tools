"""Catalog and identity references."""

from zentao_cli.domain.access import DomainModel


class ProjectSummary(DomainModel):
    id: int
    name: str
    status: str | None = None
    code: str | None = None


class ProductSummary(DomainModel):
    id: int
    name: str
    status: str | None = None
    line: int | None = None


class EntityReference(DomainModel):
    id: int | str | None = None
    name: str = ""


class PersonReference(DomainModel):
    account: str = ""
    name: str = ""


__all__ = ["EntityReference", "PersonReference", "ProductSummary", "ProjectSummary"]
