"""Bug creation: read-only form discovery plus the journaled create operation.

The server form endpoint is the only source of truth for modules, types,
versions, severities, priorities and assignable accounts; the local enums only
name known values and preferred defaults, they never reject a server value.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Protocol, cast
from uuid import uuid4

from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    BackendName,
    CommandError,
)
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.constants import (
    DEFAULT_BUG_TYPE,
    DEFAULT_BUG_VERSION,
    EVIDENCE_EXTENSION,
    MAX_ASSIGNABLE_PEOPLE,
    MAX_CREATE_SCAN,
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
    PNG_SIGNATURE,
)
from zentao_cli.modules.bugs.creation_models import (
    BugCreateDraft,
    BugCreatePlan,
    BugCreatePrecondition,
    BugCreationOptions,
    BugFormDefaults,
    ExistingBug,
)
from zentao_cli.modules.bugs.creation_policy import (
    adoption_candidates,
    build_payload,
    capped,
    created_bug_id,
    duplicate_result,
    existing_summary,
    existing_title_matches,
    normalize_draft,
    normalize_title,
    opened_build_source,
    preferred,
    preferred_priority,
    preferred_severity,
    resolve_defaults,
    result_from_detail,
    validate_against_options,
)
from zentao_cli.modules.bugs.enums import (
    AssigneeEvidence,
    BugCreateError,
    BugFormError,
    BugOperation,
)
from zentao_cli.modules.bugs.models import (
    BugDetail,
    BugQuery,
    BugScope,
    BugStatus,
    BugSummary,
)
from zentao_cli.modules.bugs.mutation_models import EvidenceFile
from zentao_cli.modules.bugs.ports import BugFormPort, BugReadPort, BugWritePort
from zentao_cli.modules.catalog.models import PersonReference
from zentao_cli.platform.operations.models import JournalRecord, OperationError
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.uploads import UploadStepRunner
from zentao_cli.platform.operations.workflow import OperationPipeline
from zentao_cli.security import sanitize_text

_ASSIGNEES_FIELD = "assignees"


async def assignables_with_evidence(
    port: BugFormPort, product_id: int, project_id: int | None
) -> tuple[tuple[PersonReference, ...], AssigneeEvidence]:
    """An unparseable or failing people list degrades instead of aborting."""

    try:
        people = await port.assignables(product_id, project_id)
    except ApiError:
        # Session expiry is an AuthenticationError, so it still surfaces.
        return (), AssigneeEvidence.UNAVAILABLE
    if not people:
        return (), AssigneeEvidence.UNAVAILABLE
    return people, AssigneeEvidence.FORM_SELECT


class BugCreationService:
    """Owns read-only Bug creation discovery; writing a Bug is a separate module."""

    def __init__(self, port: BugFormPort) -> None:
        self._port = port

    def _supported(self) -> None:
        if self._port.backend_name != BackendName.LEGACY:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前后端不支持 Bug 创建表单选项发现",
                details={
                    "backend": self._port.backend_name,
                    "capability": BugOperation.OPTIONS,
                },
            )

    async def options(
        self, product_id: int, project_id: int | None = None
    ) -> BugCreationOptions:
        self._supported()
        if product_id < 1 or (project_id is not None and project_id < 1):
            raise CommandError(
                BugFormError.INVALID_SCOPE,
                "产品与项目 ID 必须是正整数",
                details={"product_id": product_id, "project_id": project_id},
            )
        form = await self._port.form_options(product_id, project_id)
        assignees, evidence = await assignables_with_evidence(
            self._port, product_id, project_id
        )
        people, people_cut = capped(assignees, MAX_ASSIGNABLE_PEOPLE)
        truncated = (*form.truncated, _ASSIGNEES_FIELD) if people_cut else form.truncated
        return BugCreationOptions(
            product_id=product_id,
            project_id=project_id,
            modules=form.modules,
            types=form.types,
            versions=form.versions,
            severities=form.severities,
            priorities=form.priorities,
            truncated=truncated,
            assignees=people,
            assignee_evidence=evidence,
            defaults=BugFormDefaults(
                type=preferred(form.types, DEFAULT_BUG_TYPE.value),
                version=preferred(form.versions, DEFAULT_BUG_VERSION),
                severity=preferred_severity(form.severities),
                priority=preferred_priority(form.priorities),
            ),
        )


class BugCreatePort(BugFormPort, BugReadPort, BugWritePort, Protocol):
    """Everything one creation needs: form facts, the scan and the single write."""

    async def create_bug(self, payload: JsonObject) -> JsonObject: ...

    async def create_page_builds(
        self, product_id: int, branch: str, module_id: int, project_id: int
    ) -> tuple[str, ...]: ...


class BugCreateService:
    """Plan, execute once and verify one Bug creation; never resends a write."""

    operation = BugOperation.CREATE
    plan_type = BugCreatePlan
    whole_state_readback = True

    def __init__(self, port: BugCreatePort, store: OperationStore) -> None:
        self.port = port
        self.store = store
        self.pipeline = OperationPipeline(store)
        self.uploads = UploadStepRunner(store)
        self._album_uid: str | None = None
        # Precondition result for the current apply: a same-title Bug stops the write.
        self._duplicate: ExistingBug | None = None

    def _supported(self) -> None:
        if self.port.backend_name != BackendName.LEGACY:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE,
                "当前后端不支持创建 Bug",
                details={
                    "backend": self.port.backend_name,
                    "capability": BugOperation.CREATE,
                },
            )

    async def actor(self) -> str:
        return (await self.port.me()).account

    async def plan(
        self, draft: BugCreateDraft, images: tuple[Path, ...] = ()
    ) -> BugCreatePlan:
        self._supported()
        normalized = normalize_draft(draft)
        options = await self.port.form_options(
            normalized.product_id, normalized.project_id
        )
        assignees, evidence = await assignables_with_evidence(
            self.port, normalized.product_id, normalized.project_id
        )
        resolved = resolve_defaults(normalized, options)
        page_builds = await self._page_builds(resolved)
        validate_against_options(
            resolved, options, assignees, evidence, page_builds=page_builds
        )
        recent = await self._recent_checked(
            resolved.product_id, title=resolved.title, operation_id=None
        )
        plan = BugCreatePlan(
            operation_id=uuid4(),
            scope=self.store.scope,
            actor=await self.actor(),
            payload=build_payload(resolved),
            precondition=BugCreatePrecondition(
                product_id=resolved.product_id,
                project_id=resolved.project_id,
                module_id=resolved.module_id,
                before_max_bug_id=max((bug.id for bug in recent), default=0),
                existing_bugs=existing_title_matches(recent, resolved.title),
                assignee_evidence=evidence,
                opened_build_source=opened_build_source(
                    page_builds, [item.value for item in options.versions]
                ),
                evidence=self._evidence_files(images),
            ),
        )
        self.pipeline.freeze(plan)
        return plan

    async def plan_document(
        self, draft: BugCreateDraft, images: tuple[Path, ...] = ()
    ) -> JsonObject:
        plan = await self.plan(draft, images)
        return parse_json_object(plan.model_dump(mode="json"))

    async def precondition(self, plan: BugCreatePlan) -> None:
        """Client-side idempotency: the idempotency gate this server cannot give us.

        The instance's own duplicate protection is not trustworthy (two identical
        `qa bug create --execute` runs produced two Bugs), so a same-title Bug must
        stop the write here. An unreadable product list also stops it, because an
        unverifiable duplicate is exactly the case that must not create.
        """

        self._duplicate = None
        matches = existing_title_matches(
            await self._recent_checked(int(plan.payload.product), title=plan.payload.title),
            plan.payload.title,
        )
        if matches:
            self._duplicate = matches[0]

    async def _recent_checked(
        self,
        product_id: int,
        *,
        title: str,
        operation_id: str | None = None,
    ) -> tuple[BugSummary, ...]:
        """Bounded product scan, retried once; never guessed when unreadable."""

        last_error: Exception | None = None
        for _ in range(2):
            try:
                return await self._recent(product_id)
            except AuthenticationError:
                raise
            except Exception as error:  # transport/permission/business error
                last_error = error
        raise CommandError(
            OperationError.PRECONDITION_FAILED,
            "无法确认同标题 Bug 是否已存在；已停止创建，未发起任何写入",
            details={
                "operation_id": operation_id,
                "title": title,
                "error_type": type(last_error).__name__,
                "reason": sanitize_text(str(last_error)),
                "retried": True,
                "bug_created": False,
                "recovery": "plan",
            },
        ) from None

    async def prepare(self, plan: BugCreatePlan, record: JournalRecord) -> None:
        self._album_uid = None
        if self._duplicate is not None:
            # Repeat create: nothing to upload, nothing to send.
            return
        files = plan.precondition.evidence
        if not files:
            return
        contents: list[tuple[str, bytes]] = []
        for item in files:
            path = Path(item.path)
            if not path.is_file() or path.stat().st_size != item.size:
                raise CommandError(OperationError.INPUT_CHANGED, "计划中的图片文件已变化")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != item.sha256:
                raise CommandError(OperationError.INPUT_CHANGED, "计划中的图片内容已变化")
            contents.append((item.name, content))
        record["uploaded"] = []
        try:
            self._album_uid = await self.uploads.run(record, contents, self._upload)
        except CommandError as error:
            # Nothing was submitted yet: the plan stays valid for a retry.
            raise CommandError(
                OperationError.NOT_SUBMITTED,
                "图片上传未成功；未创建 Bug",
                details={
                    "operation_id": record["operation_id"],
                    "upload_error": str(error.message),
                    "reason": error.details,
                    "comment_submitted": False,
                    "bug_created": False,
                    "recovery": "plan",
                },
            ) from None

    async def _upload(self, name: str, content: bytes, uid: str) -> JsonObject:
        return await self.port.upload_image(name, content, uid)

    async def send(self, plan: BugCreatePlan, record: JournalRecord) -> None:
        if self._duplicate is not None:
            # Zero transport writes for an already existing same-title Bug.
            _journal(record)["existing_bug_id"] = self._duplicate.id
            self.store.save(record)
            return
        document = plan.payload.model_dump(mode="json")
        files = plan.precondition.evidence
        if files:
            uid = self._album_uid
            if uid is None:
                raise CommandError(
                    OperationError.INVALID_RECORD, "缺少本次上传会话，不能创建 Bug"
                )
            uploaded = [item["id"] for item in record.get("uploaded", [])]
            if len(uploaded) != len(files):
                raise CommandError(
                    OperationError.INVALID_RECORD, "已上传图片数量与计划不一致"
                )
            document["uid"] = uid
            document["images"] = uploaded
        response = await self.port.create_bug(document)
        identifier = created_bug_id(response)
        if identifier is not None:
            # Persist the id before any read-back so a restart never resends.
            _journal(record)["created_bug_id"] = identifier
            self.store.save(record)

    async def readback(
        self, plan: BugCreatePlan, record: JournalRecord
    ) -> JsonObject | None:
        if self._duplicate is not None:
            return duplicate_result(self._duplicate).model_dump(mode="json")
        uploaded = _uploaded_ids(record)
        recorded = _journal(record).get("created_bug_id")
        if isinstance(recorded, int):
            return await self._result(plan, recorded, adopted=False, uploaded=uploaded)
        recent = [
            existing_summary(bug) for bug in await self._recent(int(plan.payload.product))
        ]
        candidates = adoption_candidates(recent, plan, plan.actor)
        if len(candidates) == 1:
            return await self._result(
                plan, candidates[0].id, adopted=True, uploaded=uploaded
            )
        if len(candidates) > 1:
            # Several new same-title Bugs: none can be adopted safely.
            return None
        wanted = normalize_title(plan.payload.title)
        matches = [bug for bug in recent if normalize_title(bug.title) == wanted]
        if not matches:
            return None
        return duplicate_result(matches[0]).model_dump(mode="json")

    async def _result(
        self,
        plan: BugCreatePlan,
        bug_id: int,
        *,
        adopted: bool,
        uploaded: tuple[int, ...],
    ) -> JsonObject | None:
        detail = await self.port.bug(bug_id)
        result = result_from_detail(plan, detail, plan.actor, adopted=adopted)
        if result is None:
            return None
        if not _images_verified(plan, detail, uploaded):
            return None
        return result.model_dump(mode="json")


    async def _page_builds(self, draft: BugCreateDraft) -> tuple[str, ...]:
        """The creation page form is the only vendor source of `openedBuild`."""

        try:
            return await self.port.create_page_builds(
                draft.product_id,
                draft.branch,
                draft.module_id,
                draft.project_id or 0,
            )
        except ApiError:
            # An unreadable form never blocks creation: the source is recorded
            # as unvalidated instead of rejecting a value the server may accept.
            return ()

    def _evidence_files(self, images: tuple[Path, ...]) -> tuple[EvidenceFile, ...]:
        """Freeze the image bytes' identity now so apply can never upload others."""

        if not images:
            return ()
        if len(images) > MAX_EVIDENCE_FILES:
            raise CommandError(
                BugCreateError.INVALID_DRAFT,
                f"最多支持 {MAX_EVIDENCE_FILES} 张 PNG 图片",
                details={"count": len(images), "max": MAX_EVIDENCE_FILES},
            )
        files: list[EvidenceFile] = []
        for path in images:
            resolved = path.expanduser().resolve()
            if not resolved.is_file() or not 0 < resolved.stat().st_size <= MAX_EVIDENCE_BYTES:
                raise CommandError(
                    BugCreateError.INVALID_DRAFT,
                    "图片文件不存在或超过 10 MiB",
                    details={"path": str(resolved)},
                )
            content = resolved.read_bytes()
            if (
                resolved.suffix.lower() != f".{EVIDENCE_EXTENSION}"
                or not content.startswith(PNG_SIGNATURE)
            ):
                raise CommandError(
                    BugCreateError.INVALID_DRAFT,
                    "当前仅支持 PNG 图片",
                    details={"path": str(resolved)},
                )
            files.append(
                EvidenceFile(
                    path=str(resolved),
                    name=resolved.name,
                    size=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
            )
        return tuple(files)

    async def _recent(self, product_id: int) -> tuple[BugSummary, ...]:
        query = BugQuery(
            scope=BugScope.PRODUCT,
            product_ids=(product_id,),
            statuses=(BugStatus.ALL,),
            order_by="id_desc",
            page_size=MAX_CREATE_SCAN,
            # Bound the scan: the product may hold thousands of Bugs and the
            # adoption window only needs the newest page.
            limit=MAX_CREATE_SCAN,
        )
        return await self.port.bugs(query)

    async def apply(
        self, plan: BugCreatePlan | JsonObject, *, confirm: int | None = None
    ) -> JsonObject:
        self._supported()
        typed = plan if isinstance(plan, BugCreatePlan) else BugCreatePlan.model_validate(plan)
        expected = int(typed.payload.product) if confirm is None else confirm
        if expected != int(typed.payload.product):
            raise CommandError("CONFIRMATION_MISMATCH", "确认值必须与计划的产品 ID 一致")
        document = (
            plan if isinstance(plan, dict) else parse_json_object(plan.model_dump(mode="json"))
        )
        outcome = await self.pipeline.apply(self, typed, document)
        return outcome.result

    async def verify(self, target: JournalRecord | str) -> JsonObject:
        record = self._record(target)
        return (await self.pipeline.verify(self, record)).result

    async def resume(self, record: JournalRecord) -> JsonObject:
        return (await self.pipeline.resume(self, record)).result

    def _record(self, target: JournalRecord | str) -> JournalRecord:
        record = self.store.read(target) if isinstance(target, str) else target
        if record is None or record["operation"] != BugOperation.CREATE:
            raise CommandError(OperationError.NOT_FOUND, "未找到当前范围内的创建操作")
        return record


def _journal(record: JournalRecord) -> dict[str, Any]:
    """Creation keeps one recovery fact beyond the typed journal core."""

    return cast("dict[str, Any]", record)


def _uploaded_ids(record: JournalRecord) -> tuple[int, ...]:
    return tuple(int(item["id"]) for item in record.get("uploaded", []))


def _images_verified(
    plan: BugCreatePlan, detail: BugDetail, uploaded: tuple[int, ...]
) -> bool:
    """Every frozen image must be attached and referenced inside the steps."""

    if not plan.precondition.evidence:
        return True
    if len(uploaded) != len(plan.precondition.evidence):
        return False
    attached = {item.id for item in detail.attachments}
    if not set(uploaded) <= attached:
        return False
    return all(f"file-read-{file_id}.png" in detail.steps for file_id in uploaded)


__all__ = [
    "BugCreatePort",
    "BugCreateService",
    "BugCreationService",
    "assignables_with_evidence",
    "capped",
    "preferred",
    "preferred_priority",
    "preferred_severity",
]
