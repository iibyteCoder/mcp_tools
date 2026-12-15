"""U6b: client-side duplicate gate — a same-title Bug must stop the create."""

from __future__ import annotations

import pytest

from zentao_cli.domain import ApiError, CommandError, IdentitySummary
from zentao_cli.modules.bugs.adapters.detail import build_bug_detail
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.models import BugSummary
from zentao_cli.modules.catalog.models import EntityReference, PersonReference
from zentao_cli.platform.operations.models import OperationError
from zentao_cli.platform.operations.store import OperationStore

PRODUCT_ID = 62
PROJECT_ID = 369
TITLE = "[U6b] 同标题幂等验证"
STEPS = "[步骤]\n1. 打开页面\n[期望]\n只创建一次"
ACCOUNT = "operator"
EXISTING_ID = 74501
CREATED_ID = 74503


def created_detail(bug_id: int = CREATED_ID) -> object:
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
            "actions": {
                "1": {"id": 11, "actor": ACCOUNT, "action": "opened", "comment": ""},
            },
        }
    )


def form_options() -> BugFormOptions:
    return BugFormOptions(
        modules=(BugModuleOption(id=0, name="/"),),
        types=(FormOption(value="codeerror", label="代码错误"),),
        versions=(FormOption(value="trunk", label="主干"),),
        severities=tuple(FormOption(value=str(i), label=str(i)) for i in (1, 2, 3, 4)),
        priorities=tuple(FormOption(value=str(i), label=str(i)) for i in (1, 2, 3, 4)),
    )


def draft(**overrides: object) -> BugCreateDraft:
    values: dict[str, object] = {
        "product_id": PRODUCT_ID,
        "project_id": PROJECT_ID,
        "title": TITLE,
        "steps": STEPS,
    }
    values.update(overrides)
    return BugCreateDraft.model_validate(values)


class Gateway:
    backend_name = "legacy"

    def __init__(
        self,
        *,
        recent: tuple[BugSummary, ...] = (),
        read_errors: tuple[Exception, ...] = (),
        read_after_plan: tuple[BugSummary, ...] | None = None,
    ) -> None:
        self.recent = list(recent)
        self.read_errors = list(read_errors)
        self.read_after_plan = read_after_plan
        self.writes = 0
        self.uploads = 0
        self.reads = 0

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account=ACCOUNT, display_name="Operator")

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        return form_options()

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        return (PersonReference(account="chenw", name="陈薇"),)

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        return ("trunk", "296")

    async def bugs(self, query: object = None) -> tuple[BugSummary, ...]:
        self.reads += 1
        if self.read_errors:
            raise self.read_errors.pop(0)
        if self.read_after_plan is not None and self.reads > 1:
            return self.read_after_plan
        return tuple(self.recent)

    async def bug(self, bug_id: int):
        assert self.writes > 0, "readback must not run when nothing was created"
        return created_detail(bug_id)

    async def upload_image(self, name: str, content: bytes, uid: str) -> dict[str, object]:
        self.uploads += 1
        raise AssertionError("a duplicate must not upload anything")

    async def create_bug(self, payload: dict[str, object]) -> dict[str, object]:
        self.writes += 1
        return {"status": "success", "locate": f"/zentao/bug-view-{CREATED_ID}.html"}


def service(tmp_path, gateway: Gateway) -> BugCreateService:
    return BugCreateService(gateway, OperationStore(tmp_path, ACCOUNT))


def existing(**overrides: object) -> BugSummary:
    values: dict[str, object] = {
        "id": EXISTING_ID,
        "title": TITLE,
        "status": "active",
        "opened_by": ACCOUNT,
    }
    values.update(overrides)
    return BugSummary.model_validate(values)


@pytest.mark.asyncio
async def test_plan_records_existing_bugs(tmp_path) -> None:
    gateway = Gateway(recent=(existing(), existing(id=74502)))
    plan = await service(tmp_path, gateway).plan(draft())

    assert [bug.id for bug in plan.precondition.existing_bugs] == [74501, 74502]
    assert gateway.writes == 0 and gateway.uploads == 0


@pytest.mark.asyncio
async def test_existing_same_title_returns_duplicate_with_zero_writes(tmp_path) -> None:
    gateway = Gateway(recent=(existing(),))
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())

    result = await flow.apply(plan)

    assert result["outcome"] == "duplicate_existing"
    assert result["bug_id"] == EXISTING_ID
    assert result["matched"] == ["title"]
    assert result["existing"] is True
    assert gateway.writes == 0 and gateway.uploads == 0


@pytest.mark.asyncio
async def test_duplicate_detected_at_apply_time_not_only_at_plan(tmp_path) -> None:
    gateway = Gateway(read_after_plan=(existing(),))
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())
    assert plan.precondition.existing_bugs == ()

    result = await flow.apply(plan)

    assert result["outcome"] == "duplicate_existing"
    assert result["bug_id"] == EXISTING_ID
    assert gateway.writes == 0 and gateway.uploads == 0


@pytest.mark.asyncio
async def test_title_comparison_ignores_extra_whitespace(tmp_path) -> None:
    gateway = Gateway(recent=(existing(title="  [U6b]   同标题幂等验证 "),))
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())

    result = await flow.apply(plan)

    assert result["outcome"] == "duplicate_existing"
    assert gateway.writes == 0


@pytest.mark.asyncio
async def test_unreadable_product_list_fails_plan_without_creating(tmp_path) -> None:
    gateway = Gateway(read_errors=(ApiError("502 Bad Gateway"), ApiError("502 Bad Gateway")))
    flow = service(tmp_path, gateway)

    with pytest.raises(CommandError) as error:
        await flow.plan(draft())

    assert error.value.code == OperationError.PRECONDITION_FAILED
    assert error.value.details["bug_created"] is False
    assert gateway.writes == 0 and gateway.uploads == 0


@pytest.mark.asyncio
async def test_apply_read_failure_after_plan_blocks_creation(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())
    gateway.read_errors = [ApiError("502 Bad Gateway"), ApiError("502 Bad Gateway")]

    with pytest.raises(CommandError) as error:
        await flow.apply(plan)

    assert error.value.code == OperationError.PRECONDITION_FAILED
    assert error.value.details["bug_created"] is False
    assert error.value.details["retried"] is True
    assert gateway.writes == 0 and gateway.uploads == 0


@pytest.mark.asyncio
async def test_transient_read_failure_is_retried_once(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())
    gateway.read_errors = [ApiError("502 Bad Gateway")]

    result = await flow.apply(plan)

    assert result["outcome"] == "created"
    assert result["bug_id"] == CREATED_ID
    assert gateway.writes == 1


@pytest.mark.asyncio
async def test_unique_title_still_creates(tmp_path) -> None:
    gateway = Gateway(recent=(existing(title="完全不同的标题"),))
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())

    result = await flow.apply(plan)

    assert result["outcome"] == "created"
    assert gateway.writes == 1
    assert plan.precondition.existing_bugs == ()


@pytest.mark.asyncio
async def test_closed_same_title_still_counts_as_existing(tmp_path) -> None:
    gateway = Gateway(recent=(existing(status="closed"),))
    flow = service(tmp_path, gateway)
    plan = await flow.plan(draft())

    result = await flow.apply(plan)

    assert result["outcome"] == "duplicate_existing"
    assert result["status"] == "closed"
    assert gateway.writes == 0
