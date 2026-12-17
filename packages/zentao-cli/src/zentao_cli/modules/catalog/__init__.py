"""Public catalog resource interface."""

from .adapters.gateway import CatalogGateway
from .builds import BuildQuery, BuildReference, BuildSelection, resolve_build
from .capabilities import CAPABILITIES
from .models import EntityReference, PersonReference, ProjectSummary
from .rendering import render_catalog
from .service import CatalogService

__all__ = [
    "BuildQuery",
    "BuildReference",
    "BuildSelection",
    "CAPABILITIES",
    "CatalogGateway",
    "CatalogService",
    "EntityReference",
    "PersonReference",
    "ProjectSummary",
    "render_catalog",
    "resolve_build",
]
