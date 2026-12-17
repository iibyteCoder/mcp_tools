"""The implemented-operation catalog assembled from typed module declarations."""

from __future__ import annotations

from zentao_cli.domain.capabilities import OperationCapability
from zentao_cli.modules.bugs.capabilities import CAPABILITIES as BUG_CAPABILITIES
from zentao_cli.modules.catalog.capabilities import CAPABILITIES as CATALOG_CAPABILITIES
from zentao_cli.modules.efforts.capabilities import CAPABILITIES as EFFORT_CAPABILITIES
from zentao_cli.modules.tasks.capabilities import CAPABILITIES as TASK_CAPABILITIES
from zentao_cli.workflows.daily.capabilities import CAPABILITIES as DAILY_CAPABILITIES


def capability_catalog() -> list[OperationCapability]:
    declarations = (
        *BUG_CAPABILITIES,
        *CATALOG_CAPABILITIES,
        *TASK_CAPABILITIES,
        *EFFORT_CAPABILITIES,
        *DAILY_CAPABILITIES,
    )
    names = [item.operation for item in declarations]
    if len(names) != len(set(names)):
        raise ValueError("Duplicate operation capability declaration")
    return sorted(declarations, key=lambda item: item.operation)


__all__ = ["capability_catalog"]
