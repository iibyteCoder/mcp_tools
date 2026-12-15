"""U3 plan layer: server-authoritative validation with zero writes."""

from __future__ import annotations

import pytest

from zentao_cli.domain import ApiError, CommandError, IdentitySummary
from zentao_cli.modules.bugs.creation import BugCreateService
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugFormOptions,
    BugModuleOption,
    FormOption,
)
from zentao_cli.modules.bugs.models import BugSummary
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import OperationState
from zentao_cli.platform.operations.store import OperationStore

PRODUCT_ID = 62
PROJECT_ID = 369
TITLE = "[U3] 创建链路验证"
STEPS = "[步骤]\n1. 打开提 Bug 页面\n[结果]\n表单正常\n[期望]\n可提交"
PAGE_BUILDS = ("trunk", "296", "293", "290", "259")
ACCOUNT = "operator"


def form_options() -> BugFormOptions:
    return BugFormOptions(
        modules=(
            BugModuleOption(id=0, name="/"),
            BugModuleOption(id=3857, name="/首页"),
        ),
        types=(
            FormOption(value="codeerror", label="代码错误"),
            FormOption(value="suggest", label="优化建议"),
        ),
        versions=(FormOption(value="trunk", label="主干"), FormOption(value="259", label="1.0")),
        severities=tuple(FormOption(value=str(level), label=str(level)) for level in (1, 2, 3, 4)),
        priorities=tuple(FormOption(value=str(level), label=str(level)) for level in (1, 2, 3, 4)),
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
        page_builds: tuple[str, ...] = PAGE_BUILDS,
        page_error: bool = False,
        people: tuple[PersonReference, ...] | None = None,
        recent: tuple[BugSummary, ...] = (),
    ) -> None:
        self.page_builds = page_builds
        self.page_error = page_error
        self.people = (
            people
            if people is not None
            else (PersonReference(account="chenw", name="陈薇"),)
        )
        self.recent = recent
        self.writes = 0
        self.page_reads = 0
        self.scans = 0

    async def me(self) -> IdentitySummary:
        return IdentitySummary(account=ACCOUNT, display_name="Operator")

    async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
        return form_options()

    async def assignables(
        self, product_id: int, project_id: int | None
    ) -> tuple[PersonReference, ...]:
        return self.people

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]:
        self.page_reads += 1
        if self.page_error:
            raise ApiError("创建页不可读")
        return self.page_builds

    async def bugs(self, query: object = None) -> tuple[BugSummary, ...]:
        self.scans += 1
        return self.recent

    async def bug(self, bug_id: int):  # pragma: no cover - plan must not read one Bug
        raise AssertionError("计划阶段不得读取单个 Bug")

    async def create_bug(self, payload: object) -> dict[str, object]:  # pragma: no cover
        self.writes += 1
        raise AssertionError("计划阶段不得写入")


def service(tmp_path, gateway: Gateway) -> BugCreateService:
    return BugCreateService(gateway, OperationStore(tmp_path, ACCOUNT))


@pytest.mark.asyncio
async def test_plan_writes_nothing_and_freezes_server_defaults(tmp_path) -> None:
    gateway = Gateway()
    flow = service(tmp_path, gateway)

    plan = await flow.plan(draft())

    assert gateway.writes == 0
    assert plan.payload.status == "active"
    assert plan.payload.type == "codeerror"
    assert plan.payload.severity == "3" and plan.payload.pri == "3"
    assert plan.payload.branch == "trunk"
    assert plan.payload.project == str(PROJECT_ID)
    assert plan.payload.steps.startswith("<p>[步骤]</p>")
    assert plan.precondition.product_id == PRODUCT_ID
    assert plan.precondition.before_max_bug_id == 0
    assert plan.precondition.existing_bugs == ()
    assert plan.precondition.opened_build_source == "form-options"
    assert plan.actor == ACCOUNT
    record = flow.store.read(str(plan.operation_id))
    assert record is not None and record["state"] == OperationState.PLANNED
    assert record["operation"] == "bug.create"


@pytest.mark.asyncio
async def test_plan_records_existing_bugs_and_scan_boundary(tmp_path) -> None:
    recent = (
        BugSummary(id=9003, title=TITLE, status="active", opened_by=ACCOUNT),
        BugSummary(id=9002, title="其他问题", status="active"),
        BugSummary(id=8990, title=TITLE, status="closed", opened_by="someone"),
    )
    plan = await service(tmp_path, Gateway(recent=recent)).plan(draft())

    assert plan.precondition.before_max_bug_id == 9003
    assert [bug.id for bug in plan.precondition.existing_bugs] == [9003, 8990]


@pytest.mark.asyncio
async def test_creation_page_build_296_is_accepted(tmp_path) -> None:
    plan = await service(tmp_path, Gateway()).plan(draft(opened_build=("296",)))

    assert plan.payload.openedBuild == ("296",)
    assert plan.precondition.opened_build_source == "form-options"


@pytest.mark.asyncio
async def test_build_outside_creation_page_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(opened_build=("999",)))

    assert error.value.code == "VERSION_NOT_AVAILABLE"


@pytest.mark.asyncio
async def test_unreadable_creation_page_allows_build_and_records_source(tmp_path) -> None:
    gateway = Gateway(page_error=True)

    plan = await service(tmp_path, gateway).plan(draft(opened_build=("296",)))

    assert plan.payload.openedBuild == ("296",)
    assert plan.precondition.opened_build_source == "field-options"
    assert gateway.writes == 0


@pytest.mark.asyncio
async def test_unreadable_page_without_field_versions_is_unvalidated(tmp_path) -> None:
    class NoVersions(Gateway):
        async def form_options(self, product_id: int, project_id: int | None) -> BugFormOptions:
            form = form_options()
            return form.model_copy(update={"versions": ()})

        async def create_page_builds(
            self, product_id: int, branch: str, module_id: int, project_id: int
        ) -> tuple[str, ...]:
            raise ApiError("创建页不可读")

    plan = await service(tmp_path, NoVersions()).plan(draft(opened_build=("296",)))

    assert plan.precondition.opened_build_source == "unvalidated"


@pytest.mark.asyncio
async def test_module_outside_tree_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(module_id=9999))

    assert error.value.code == "MODULE_NOT_IN_TREE"


@pytest.mark.asyncio
async def test_type_not_offered_by_server_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(type="not-a-bug-type"))

    assert error.value.code == "TYPE_NOT_AVAILABLE"


@pytest.mark.asyncio
async def test_assignee_outside_candidates_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(assigned_to="nobody"))

    assert error.value.code == "ASSIGNEE_NOT_AVAILABLE"


@pytest.mark.asyncio
async def test_assignee_allowed_when_candidates_unavailable(tmp_path) -> None:
    plan = await service(tmp_path, Gateway(people=())).plan(draft(assigned_to="nobody"))

    assert plan.payload.assignedTo == "nobody"
    assert plan.precondition.assignee_evidence == "unavailable"


@pytest.mark.asyncio
async def test_title_and_deadline_are_normalized(tmp_path) -> None:
    plan = await service(tmp_path, Gateway()).plan(
        draft(title="  多个   空格  标题  ", deadline="2026-12-31", keywords=("巡检, 课堂",))
    )

    assert plan.payload.title == "多个 空格 标题"
    assert plan.payload.deadline == "2026-12-31"
    assert plan.payload.keywords == "巡检,课堂"


@pytest.mark.asyncio
async def test_title_with_newline_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(title="多行\n标题"))

    assert error.value.code == "INVALID_BUG_DRAFT"


@pytest.mark.asyncio
async def test_invalid_deadline_is_rejected(tmp_path) -> None:
    with pytest.raises(CommandError) as error:
        await service(tmp_path, Gateway()).plan(draft(deadline="2026/12/31"))

    assert error.value.code == "INVALID_BUG_DRAFT"


@pytest.mark.asyncio
async def test_plan_document_exposes_payload_and_precondition(tmp_path) -> None:
    document = await service(tmp_path, Gateway()).plan_document(draft())

    assert document["schema_version"] == "zentao-cli.bug-create-plan/v1"
    assert document["operation"] == "bug.create"
    assert document["payload"]["title"] == TITLE
    assert document["precondition"]["opened_build_source"] == "form-options"


@pytest.mark.asyncio
async def test_plan_rejects_non_legacy_backend(tmp_path) -> None:
    class Rest(Gateway):
        backend_name = "rest-v1"

    with pytest.raises(CommandError) as error:
        await service(tmp_path, Rest()).plan(draft())

    assert error.value.code == "CAPABILITY_UNAVAILABLE"
