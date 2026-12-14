from zentao_cli.modules.catalog.builds import BuildQuery, BuildReference
from zentao_cli.modules.catalog.models import ProductSummary, ProjectSummary
from zentao_cli.modules.catalog.service import CatalogService


class CatalogFixture:
    async def projects(self) -> tuple[ProjectSummary, ...]:
        return (
            ProjectSummary(id=1, name="Course analysis", code="TCA"),
            ProjectSummary(id=2, name="Unrelated", code="OTHER"),
        )

    async def products(self) -> tuple[ProductSummary, ...]:
        return (ProductSummary(id=3, name="Teaching"), ProductSummary(id=4, name="Other"))

    async def builds(self, query: BuildQuery) -> tuple[BuildReference, ...]:
        return (
            BuildReference(id="release-5", name="Stable", project_id=query.project_id),
            BuildReference(id="6", name="Preview", project_id=query.project_id),
        )


async def test_catalog_filters_preserve_models_until_presentation() -> None:
    service = CatalogService(CatalogFixture())

    projects = await service.projects("tca")
    products = await service.products("TEACH")
    builds = await service.builds(BuildQuery(project_id=1, search="RELEASE"))

    assert projects == (ProjectSummary(id=1, name="Course analysis", code="TCA"),)
    assert products == (ProductSummary(id=3, name="Teaching"),)
    assert builds == (BuildReference(id="release-5", name="Stable", project_id=1),)
