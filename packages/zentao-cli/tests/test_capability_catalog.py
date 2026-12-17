import pytest
from pydantic import ValidationError

from zentao_cli.application.capabilities import capability_catalog
from zentao_cli.domain.access import BackendName
from zentao_cli.domain.capabilities import (
    OperationCapability,
    Permission,
    ServerSupport,
    Verification,
)


def test_discovery_declares_unique_operations_without_claiming_object_permission():
    items = capability_catalog()
    assert len({item.operation for item in items}) == len(items)
    assert all(item.permission is Permission.UNKNOWN for item in items)
    assert all(item.server_support is ServerSupport.UNKNOWN for item in items)
    assert all(item.verification is Verification.CONTROLLED_TESTS for item in items)
    comment = next(item for item in items if item.operation == "bug.comment")
    assert comment.backends == (BackendName.LEGACY,)
    assert comment.limits["max_files"] == 10
    assert comment.model_dump(mode="json")["backends"] == ["legacy"]


def test_capability_rejects_unknown_categories_and_non_json_limits():
    with pytest.raises(ValidationError):
        OperationCapability.model_validate({"operation": "test.read", "backends": ["invented"]})
    with pytest.raises(ValidationError):
        OperationCapability.model_validate(
            {"operation": "test.read", "backends": ["legacy"], "permission": "probably"}
        )
    with pytest.raises(ValidationError):
        OperationCapability.model_validate(
            {"operation": "test.read", "backends": ["legacy"], "limits": {"unsupported": object()}}
        )
