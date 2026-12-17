"""W6: legacy journal compatibility — recovery facts, one schema guard, frozen keys.

The fixtures here are synthetic: no real journal content is copied, and every
network port is a local double.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any
from uuid import uuid4

import pytest

from zentao_cli.domain import BackendCapabilities, CommandError, IdentitySummary
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.comments import CommentWorkflow
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.models import BugSummary
from zentao_cli.modules.bugs.resolution import BugResolutionService, FrozenResolution
from zentao_cli.modules.bugs.resolution_models import (
    Resolution,
    ResolveIntent,
    ResolveMode,
    ResolvePlan,
)
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationState,
    StepState,
    require_current_schema,
)
from zentao_cli.platform.operations.store import OperationStore

ACCOUNT = "operator"
PRODUCT_ID = 62
PROJECT_ID = 369
TITLE = "[W6] 旧记录兼容验证"
STEPS = "[步骤]\n1. 打开页面"
CREATED_ID = 9001
EXISTING_ID = 74501
SCOPE = "w6-server-account"


def created_detail(bug_id: int = CREATED_ID) -> Any:
    return build_bug_detail(
        {
            "bug": {
                "id": bug_id,
                "title": TITLE,
                "status": "active",
                "product": PRODUCT_ID,
                "project": PROJECT_ID,
                "module": 0,
                "severity": 3,
                "pri": 3,
                "type": "codeerror",
                "openedBuild": "trunk",
                "assignedTo": "chenw",
                "openedBy": ACCOUNT,
            },
            "users": {"chenw": "陈薇"},
            "actions": {"1": {"id": 11, "actor": ACCOUNT, "action": "opened", "comment": ""}},
        }
    )


class CreationGateway:
    backend_name = "legacy"

    def __init__(self) -> None:
        self.writes = 0
        self.scans = 0
        self.reads: list[int] = []

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account=ACCOUNT, display_name="Operator")

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        return BugFormOptions(
            modules=(BugModuleOption(id=0, name="/"),),
            types=(FormOption(value="codeerror", label="代码错误"),),
            versions=(FormOption(value="trunk", label="主干"),),
            severities=tuple(
                FormOption(value=str(level), label=str(level)) for level in range(1, 5)
            ),
            priorities=tuple(
                FormOption(value=str(level), label=str(level)) for level in range(1, 5)
            ),
        )

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        return (PersonReference(account="chenw", name="陈薇"),)

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        return ("trunk",)

    async def bugs(self, query: object = None) -> tuple[BugSummary, ...]:
        self.scans += 1
        return ()

    async def bug(self, bug_id: int) -> Any:
        self.reads.append(bug_id)
        return created_detail(bug_id)

    async def create_bug(self, payload: dict[str, object]) -> dict[str, object]:
        self.writes += 1
        return {"locate": f"/zentao/bug-view-{CREATED_ID}.html"}


def comment_detail() -> Any:
    return build_bug_detail(
        {
            "bug": {"id": 7, "title": "示例", "status": "active", "assignedTo": "alice"},
            "actions": {
                "1": {"id": 1, "actor": "alice", "action": "commented", "comment": "旧备注"}
            },
            "users": {"alice": "Alice"},
        }
    )


class CommentGateway:
    backend_name = "legacy"
    capabilities = BackendCapabilities(bug_workflow=True)

    def __init__(self) -> None:
        self.writes = 0
        self.reads = 0

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account="alice", display_name="Alice")

    async def bug(self, bug_id: int) -> Any:
        self.reads += 1
        return comment_detail()

    async def comment_bug(
        self, bug_id: int, body: str, uid: str, images: tuple[int, ...] = ()
    ) -> dict[str, object]:
        self.writes += 1
        return {}

    async def upload_image(self, name: str, content: bytes, uid: str) -> dict[str, object]:
        raise AssertionError("旧记录守卫必须在任何上传之前运行")

    async def download_file(self, file_id: int, extension: str, path: Any) -> None:
        raise AssertionError("旧记录守卫必须在任何下载之前运行")


class ResolutionGateway:
    backend_name = "legacy"
    capabilities = BackendCapabilities(bug_workflow=True)

    def __init__(self) -> None:
        self.writes = 0
        self.reads = 0

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account="alice", display_name="Alice")

    async def bug(self, bug_id: int) -> Any:
        self.reads += 1
        return build_bug_detail(
            {
                "bug": {
                    "id": bug_id,
                    "title": "Bug",
                    "status": "active",
                    "resolution": "",
                    "resolvedBuild": "",
                },
                "actions": {},
            }
        )

    async def resolve_bug(self, bug_id: int, payload: dict[str, str]) -> None:
        self.writes += 1
        raise AssertionError("旧记录守卫必须在任何写入之前运行")


class ResolvedResolutionGateway(ResolutionGateway):
    """After the write: the Bug is resolved and carries one new history row."""

    async def bug(self, bug_id: int) -> Any:
        self.reads += 1
        return build_bug_detail(
            {
                "bug": {
                    "id": bug_id,
                    "title": "Bug",
                    "status": "resolved",
                    "resolution": "fixed",
                    "resolvedBuild": "trunk",
                },
                "actions": {
                    "91": {"id": 91, "actor": "alice", "action": "resolved", "comment": "修复"}
                },
            }
        )


def draft() -> BugCreateDraft:
    return BugCreateDraft(
        product_id=PRODUCT_ID,
        project_id=PROJECT_ID,
        title=TITLE,
        steps=STEPS,
    )


def runnable(record: JournalRecord) -> JournalRecord:
    """Turn a just-frozen record into one a previous process already sent."""

    record["state"] = OperationState.RUNNING
    record["steps"] = {"submit": {"state": StepState.SENDING}}
    return record


def outdated(record: JournalRecord) -> JournalRecord:
    """Strip the plan schema the way a 2.2 journal looks."""

    runnable(record)
    record["plan"].pop("schema_version")
    record["plan_digest"] = content_digest(record["plan"])
    return record


# --- judge 1: the create recovery facts are typed as optional journal keys ---


def test_journal_record_declares_optional_create_recovery_facts() -> None:
    optional = set(JournalRecord.__optional_keys__)
    required = set(JournalRecord.__required_keys__)

    assert {"existing_bug_id", "created_bug_id"} <= optional
    assert not {"existing_bug_id", "created_bug_id"} & required


def test_create_recovery_facts_survive_the_journal_roundtrip(tmp_path) -> None:
    store = OperationStore(tmp_path, SCOPE)
    identifier = str(uuid4())
    record = store.create(
        identifier, "bug.create", {"schema_version": "zentao-cli.bug-create-plan/v1"}
    )
    record["created_bug_id"] = CREATED_ID
    record["existing_bug_id"] = EXISTING_ID
    store.save(record)

    loaded = store.read(identifier)
    assert loaded is not None
    assert loaded["created_bug_id"] == CREATED_ID
    assert loaded["existing_bug_id"] == EXISTING_ID


def test_journal_without_create_recovery_facts_stays_readable(tmp_path) -> None:
    store = OperationStore(tmp_path, SCOPE)
    identifier = str(uuid4())
    record = store.create(
        identifier, "bug.create", {"schema_version": "zentao-cli.bug-create-plan/v1"}
    )
    store.save(record)

    loaded = store.read(identifier)
    assert loaded is not None
    assert "created_bug_id" not in loaded
    assert "existing_bug_id" not in loaded


# --- judge 2: readback trusts the persisted id before any remote scan ---


@pytest.mark.asyncio
async def test_readback_uses_the_persisted_created_bug_id_without_rescanning(tmp_path) -> None:
    gateway = CreationGateway()
    store = OperationStore(tmp_path, SCOPE)
    flow = BugCreateService(gateway, store)
    plan = await flow.plan(draft())
    record = store.read(str(plan.operation_id))
    assert record is not None
    record["created_bug_id"] = CREATED_ID
    store.save(runnable(record))
    scans_before = gateway.scans

    result = await flow.resume(record)

    assert result["outcome"] == "created"
    assert result["bug_id"] == CREATED_ID
    assert result["adopted"] is False
    assert gateway.writes == 0
    assert gateway.scans == scans_before
    assert gateway.reads == [CREATED_ID]


@pytest.mark.asyncio
async def test_readback_reports_the_persisted_existing_bug_as_duplicate(tmp_path) -> None:
    gateway = CreationGateway()
    store = OperationStore(tmp_path, SCOPE)
    flow = BugCreateService(gateway, store)
    plan = await flow.plan(draft())
    record = store.read(str(plan.operation_id))
    assert record is not None
    record["existing_bug_id"] = EXISTING_ID
    store.save(runnable(record))
    scans_before = gateway.scans

    result = await flow.resume(record)

    assert result["outcome"] == "duplicate_existing"
    assert result["bug_id"] == EXISTING_ID
    assert result["matched"] == ["title"]
    assert result["existing"] is True
    assert gateway.writes == 0
    assert gateway.scans == scans_before
    assert gateway.reads == []


# --- judge 3: one shared guard rejects every pre-3 journal before any I/O ---


def test_shared_guard_rejects_a_plan_without_schema_version() -> None:
    record: JournalRecord = {
        "operation_id": str(uuid4()),
        "operation": "bug.create",
        "scope": SCOPE,
        "plan": {"input": "value"},
        "plan_digest": "0" * 64,
        "state": OperationState.UNKNOWN,
        "steps": {},
    }

    with pytest.raises(CommandError) as raised:
        require_current_schema(record)

    assert raised.value.code == ErrorCode.UNSUPPORTED_RECORD
    assert raised.value.details == {"operation_id": record["operation_id"]}


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["verify", "resume"])
async def test_creation_legacy_record_is_unsupported_before_any_read(tmp_path, action) -> None:
    gateway = CreationGateway()
    store = OperationStore(tmp_path, SCOPE)
    flow = BugCreateService(gateway, store)
    plan = await flow.plan(draft())
    record = store.read(str(plan.operation_id))
    assert record is not None
    outdated(record)
    store.save(record)
    scans_before = gateway.scans

    with pytest.raises(CommandError) as raised:
        await getattr(flow, action)(record)

    assert raised.value.code == ErrorCode.UNSUPPORTED_RECORD
    assert gateway.scans == scans_before
    assert gateway.reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["verify", "resume"])
async def test_comment_legacy_record_is_unsupported_before_any_read(tmp_path, action) -> None:
    gateway = CommentGateway()
    store = OperationStore(tmp_path, SCOPE)
    flow = CommentWorkflow(gateway, store)
    plan = await flow.plan(7, "正文", ())
    record = store.read(str(plan.operation_id))
    assert record is not None
    outdated(record)
    store.save(record)
    reads_before = gateway.reads

    with pytest.raises(CommandError) as raised:
        await getattr(flow, action)(record)

    assert raised.value.code == ErrorCode.UNSUPPORTED_RECORD
    assert gateway.reads == reads_before
    assert gateway.writes == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["verify", "resume"])
async def test_resolution_legacy_record_is_unsupported_before_any_read(tmp_path, action) -> None:
    gateway = ResolutionGateway()
    store = OperationStore(tmp_path, SCOPE)
    handler = BugResolutionService(gateway, store)
    document = await handler.plan(
        ResolveIntent(
            bug_id=7,
            mode=ResolveMode.PLAN,
            resolution=Resolution.FIXED,
            build="trunk",
            comment="修复",
        )
    )
    record = store.read(str(document["operation_id"]))
    assert record is not None
    outdated(record)
    store.save(record)
    reads_before = gateway.reads

    with pytest.raises(CommandError) as raised:
        await getattr(handler, action)(record)

    assert raised.value.code == ErrorCode.UNSUPPORTED_RECORD
    assert gateway.reads == reads_before
    assert gateway.writes == 0


# --- judge 4: the removed resolve keys are ignored, `apply` is gone ---


def test_resolve_mode_no_longer_offers_apply() -> None:
    assert {item.value for item in ResolveMode} == {"inspect", "plan"}


@pytest.mark.asyncio
async def test_legacy_resolve_document_with_removed_keys_stays_readable(tmp_path) -> None:
    store = OperationStore(tmp_path, SCOPE)
    document = await BugResolutionService(ResolutionGateway(), store).plan(
        ResolveIntent(
            bug_id=7,
            mode=ResolveMode.PLAN,
            resolution=Resolution.FIXED,
            build="trunk",
            comment="修复",
        )
    )

    # New plans no longer carry the two retired compatibility keys.
    assert "confirm" not in document["intent"]
    assert "confirmation_required" not in document["plan"]
    assert "confirm" not in ResolveIntent.model_fields
    assert "confirmation_required" not in ResolvePlan.model_fields

    # All 525 local pre-cleanup resolve journals carry both keys. A synthetic
    # old-shape document (same content plus both keys) still parses; unknown
    # keys are ignored, never re-emitted.
    legacy = deepcopy(document)
    legacy["intent"]["confirm"] = None
    legacy["plan"]["confirmation_required"] = False
    frozen = FrozenResolution.model_validate(legacy)
    assert frozen.intent.mode is ResolveMode.PLAN
    assert frozen.plan.payload["resolvedBuild"] == "trunk"
    assert frozen.model_dump(mode="json") == document
    assert "confirm" not in frozen.intent.model_dump(mode="json")
    assert "confirmation_required" not in frozen.plan.model_dump(mode="json")

    # An old-shape journal in the unknown state still verifies read-only.
    legacy_store = OperationStore(tmp_path / "legacy", SCOPE)
    record = legacy_store.create(str(legacy["operation_id"]), "bug.resolve", legacy)
    record["state"] = "unknown"
    record["steps"] = {"submit": {"state": "unknown"}}
    legacy_store.save(record)
    gateway = ResolvedResolutionGateway()
    result = await BugResolutionService(gateway, legacy_store).verify(record)
    assert result["verified"] is True
    assert result["bug_id"] == 7
    assert result["action_id"] == 91
    assert gateway.writes == 0
    assert gateway.reads == 1
