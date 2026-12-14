"""Catalog resource capabilities independent of server permissions."""

from enum import StrEnum

from zentao_cli.domain.access import BackendName
from zentao_cli.domain.capabilities import OperationCapability


class CatalogOperation(StrEnum):
    PROJECT_LIST = "project.list"
    PRODUCT_LIST = "product.list"
    BUILD_LIST = "build.list"


CAPABILITIES = tuple(
    OperationCapability(operation=operation, backends=(BackendName.LEGACY, BackendName.REST_V1))
    for operation in CatalogOperation
)
