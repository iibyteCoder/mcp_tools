"""Registered operations must dispatch without knowing business resource types."""

from typing import Any
from uuid import uuid4

import pytest

from zentao_cli.domain import CommandError
from zentao_cli.platform.operations import OperationRegistry, OperationService
from zentao_cli.platform.operations.store import OperationStore


class Handler:
    async def apply(self, plan: dict[str, Any]) -> dict[str, Any]:
        return {"applied": plan["operation_id"]}

    async def verify(self, record: dict[str, Any]) -> dict[str, Any]:
        return {"verified": record["operation_id"]}

    async def resume(self, record: dict[str, Any]) -> dict[str, Any]:
        return {"resumed": record["operation_id"]}


@pytest.mark.asyncio
async def test_registry_dispatches_new_resource_without_central_branches(tmp_path):
    store = OperationStore(tmp_path, "server-account")
    registry = OperationRegistry()
    registry.register("future.action", Handler())
    service = OperationService(store, registry)
    identifier = str(uuid4())
    plan = {"operation": "future.action", "operation_id": identifier, "scope": store.scope}
    store.create(identifier, plan["operation"], plan)
    assert await service.apply(plan) == {"applied": identifier}
    assert await service.verify(identifier) == {"verified": identifier}
    assert await service.resume(identifier) == {"resumed": identifier}


def test_duplicate_handler_rejected():
    registry = OperationRegistry()
    registry.register("future.action", Handler())
    with pytest.raises(ValueError, match="future.action"):
        registry.register("future.action", Handler())


@pytest.mark.asyncio
async def test_wrong_scope_and_changed_plan_rejected_before_dispatch(tmp_path):
    store = OperationStore(tmp_path, "server-account")
    registry = OperationRegistry()
    registry.register("future.action", Handler())
    service = OperationService(store, registry)
    plan = {"operation": "future.action", "operation_id": str(uuid4()), "scope": "other"}
    with pytest.raises(CommandError, match="计划"):
        await service.apply(plan)
    plan["scope"] = store.scope
    store.create(plan["operation_id"], plan["operation"], plan)
    with pytest.raises(CommandError):
        await service.apply({**plan, "payload": "changed"})


@pytest.mark.asyncio
async def test_unknown_operation_and_missing_record_are_explicit(tmp_path):
    service = OperationService(OperationStore(tmp_path, "s"), OperationRegistry())
    with pytest.raises(CommandError) as missing:
        await service.show(str(uuid4()))
    assert missing.value.code == "OPERATION_NOT_FOUND"
    with pytest.raises(CommandError) as unsupported:
        await service.apply({"operation": "future.action", "scope": "s"})
    assert unsupported.value.code == "CAPABILITY_UNAVAILABLE"


def test_journal_rejects_invalid_execution_state(tmp_path):
    import json

    store = OperationStore(tmp_path, "s")
    identifier = str(uuid4())
    record = store.create(identifier, "future.action", {"input": "value"})
    record["state"] = "verfied"
    (store.root / f"{identifier}.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(CommandError) as raised:
        store.read(identifier)
    assert raised.value.code == "INVALID_OPERATION_RECORD"


def test_legacy_journal_roundtrips_business_recovery_fields(tmp_path):
    store = OperationStore(tmp_path, "s")
    identifier = str(uuid4())
    record = store.create(identifier, "future.action", {"input": "value"})
    record["uploaded"] = [{"id": 7, "extension": "png"}]
    record["steps"] = {"upload:0": {"state": "confirmed", "result": {"id": 7}}}
    store.save(record)
    assert store.read(identifier) == record


def test_loaded_journal_preserves_typed_states_and_absent_recovery_fields(tmp_path):
    from zentao_cli.platform.operations.models import OperationState, StepState

    store = OperationStore(tmp_path, "s")
    identifier = str(uuid4())
    record = store.create(identifier, "future.action", {"input": "value"})
    record["steps"] = {"submit": {"state": StepState.UNKNOWN}}
    store.save(record)
    loaded = store.read(identifier)
    assert loaded is not None
    assert loaded["state"] is OperationState.PLANNED
    assert loaded["steps"]["submit"]["state"] is StepState.UNKNOWN
    assert "uploaded" not in loaded
    assert "before_action_ids" not in loaded
    assert "result" not in loaded["steps"]["submit"]


@pytest.mark.parametrize(
    "field,value",
    [
        ("uploaded", None),
        ("uploaded", [{"id": "not-an-id"}]),
        ("uploaded", [{"id": 0}]),
        ("before_action_ids", None),
        ("before_action_ids", ["not-an-id"]),
    ],
)
def test_journal_rejects_malformed_recovery_facts(tmp_path, field, value):
    import json

    store = OperationStore(tmp_path, "s")
    identifier = str(uuid4())
    record = store.create(identifier, "future.action", {"input": "value"})
    record[field] = value
    (store.root / f"{identifier}.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(CommandError) as raised:
        store.read(identifier)
    assert raised.value.code == "INVALID_OPERATION_RECORD"
