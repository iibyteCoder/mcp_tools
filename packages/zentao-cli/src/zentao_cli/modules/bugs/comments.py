"""Bug comment/evidence operation: one module, two registered operations."""

from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from zentao_cli.domain import BackendName, CommandError
from zentao_cli.domain.errors import ErrorCode
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.modules.bugs.constants import (
    EVIDENCE_EXTENSION,
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
    PNG_SIGNATURE,
)
from zentao_cli.modules.bugs.enums import BugActionType, BugOperation, BugVendorField
from zentao_cli.modules.bugs.field_snapshots import business_fields
from zentao_cli.modules.bugs.mutation_models import CommentPlan, EvidenceFile
from zentao_cli.modules.bugs.permissions import permission_denied
from zentao_cli.modules.bugs.ports import BugWritePort
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
)
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.platform.operations.uploads import UploadStepRunner
from zentao_cli.platform.operations.workflow import OperationPipeline
from zentao_cli.security import sanitize_text


def normalize_body(body: str) -> str:
    return "\n".join(
        line.strip()
        for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        if line.strip()
    )


class CommentWorkflow:
    operation = (BugOperation.COMMENT, BugOperation.COMMENT_EDIT)
    plan_type = CommentPlan
    whole_state_readback = False

    def __init__(self, gateway: BugWritePort, store: OperationStore) -> None:
        self.gateway = gateway
        self.store = store
        self.pipeline = OperationPipeline(store)
        self.uploads = UploadStepRunner(store)
        self._album_uid: str | None = None

    def _supported(self) -> None:
        if self.gateway.backend_name != BackendName.LEGACY:
            raise CommandError(
                OperationError.CAPABILITY_UNAVAILABLE, "当前后端不支持独立备注和图片证据"
            )

    async def actor(self) -> str:
        return (await self.gateway.me()).account

    async def inspect(self, bug_id: int) -> JsonObject:
        self._supported()
        detail = await self.gateway.bug(bug_id)
        return {
            "bug_id": detail.id,
            "title": detail.title,
            "status": detail.status,
            "permission": (
                "denied"
                if permission_denied(detail.raw.get(BugVendorField.CAN_EDIT.value))
                else "unknown"
            ),
            "attachments": {
                "types": [EVIDENCE_EXTENSION],
                "max_bytes": MAX_EVIDENCE_BYTES,
                "max_count": MAX_EVIDENCE_FILES,
            },
        }

    async def plan(
        self,
        bug_id: int,
        body: str,
        attachments: tuple[Path, ...],
        *,
        edit_action: int | None = None,
    ) -> CommentPlan:
        self._supported()
        body = normalize_body(body)
        if not body or "\ufffd" in body or sanitize_text(body) != body:
            raise CommandError(ErrorCode.INVALID_COMMENT, "备注不能为空、含替换字符或可疑凭据文本")
        files = []
        if len(attachments) > MAX_EVIDENCE_FILES:
            raise CommandError(ErrorCode.INVALID_EVIDENCE, "最多支持 10 张 PNG 图片")
        for path in attachments:
            path = path.expanduser().resolve()
            if not path.is_file() or not 0 < path.stat().st_size <= MAX_EVIDENCE_BYTES:
                raise CommandError(ErrorCode.INVALID_EVIDENCE, "证据文件不存在或超过 10 MiB")
            content = path.read_bytes()
            if path.suffix.lower() != f".{EVIDENCE_EXTENSION}" or not content.startswith(
                PNG_SIGNATURE
            ):
                raise CommandError(ErrorCode.INVALID_EVIDENCE, "当前仅支持 PNG 图片证据")
            files.append(
                EvidenceFile(
                    path=str(path),
                    name=path.name,
                    size=len(content),
                    sha256=hashlib.sha256(content).hexdigest(),
                )
            )
        before = await self.gateway.bug(bug_id)
        if before.id != bug_id:
            raise CommandError(ErrorCode.TARGET_MISMATCH, "服务端返回了其他 Bug")
        if permission_denied(before.raw.get(BugVendorField.CAN_EDIT.value)):
            raise CommandError(ErrorCode.PERMISSION_DENIED, "当前账号没有备注编辑权限")
        actor = await self.gateway.me()
        target = next((a for a in before.actions if a.id == edit_action), None)
        if edit_action is not None and (
            target is None
            or target.actor.account != actor.account
            or target.action.casefold() != BugActionType.COMMENTED
        ):
            raise CommandError(ErrorCode.PERMISSION_DENIED, "只能编辑目标 Bug 下自己创建的备注")
        plan = CommentPlan(
            operation=BugOperation.COMMENT_EDIT
            if edit_action is not None
            else BugOperation.COMMENT,
            operation_id=uuid4(),
            scope=self.store.scope,
            bug_id=bug_id,
            body=body,
            actor=actor.account,
            evidence=tuple(files),
            before_fields=business_fields(before),
            before_action_ids=tuple(a.id for a in before.actions if a.id is not None),
            edit_action=edit_action,
            before_comment_digest=content_digest(target.comment_html) if target else None,
        )
        self.pipeline.freeze(plan)
        return plan

    async def plan_document(
        self,
        bug_id: int,
        body: str,
        attachments: tuple[Path, ...],
        *,
        edit_action: int | None = None,
    ) -> JsonObject:
        """Serialize the freshly frozen plan exactly as the journal stored it."""

        plan = await self.plan(bug_id, body, attachments, edit_action=edit_action)
        return parse_json_object(plan.model_dump(mode="json"))

    async def precondition(self, plan: CommentPlan) -> None:
        current = await self.gateway.bug(plan.bug_id)
        if business_fields(current) != plan.before_fields:
            raise CommandError(OperationError.PLAN_STALE, "Bug 业务字段已变化，请重新生成计划")
        if permission_denied(current.raw.get(BugVendorField.CAN_EDIT.value)):
            raise CommandError(OperationError.PERMISSION_DENIED, "当前账号没有备注权限")
        if plan.edit_action is not None:
            target = next((a for a in current.actions if a.id == plan.edit_action), None)
            if (
                target is None
                or target.actor.account != plan.actor
                or target.action.casefold() != BugActionType.COMMENTED
                or content_digest(target.comment_html) != plan.before_comment_digest
            ):
                raise CommandError(OperationError.PLAN_STALE, "待编辑的备注已变化或不属于当前账号")

    async def prepare(self, plan: CommentPlan, record: JournalRecord) -> None:
        # Freeze all bytes before the first remote side effect.
        contents: list[tuple[str, bytes]] = []
        for item in plan.evidence:
            path = Path(item.path)
            if not path.is_file() or path.stat().st_size != item.size:
                raise CommandError(OperationError.INPUT_CHANGED, "计划中的图片文件已变化")
            content = path.read_bytes()
            if hashlib.sha256(content).hexdigest() != item.sha256:
                raise CommandError(OperationError.INPUT_CHANGED, "计划中的图片内容已变化")
            contents.append((item.name, content))
        current = await self.gateway.bug(plan.bug_id)
        record["before_action_ids"] = [
            action.id for action in current.actions if action.id is not None
        ]
        record["uploaded"] = []
        self._album_uid = await self.uploads.run(record, contents, self._upload)

    async def _upload(self, name: str, content: bytes, uid: str) -> JsonObject:
        return await self.gateway.upload_image(name, content, uid)

    async def send(self, plan: CommentPlan, record: JournalRecord) -> None:
        uid = self._album_uid
        if uid is None:
            raise CommandError(OperationError.INVALID_RECORD, "缺少本次上传会话，不能提交备注")
        images = tuple(item["id"] for item in record["uploaded"])
        if plan.edit_action is not None:
            await self.gateway.edit_comment(plan.edit_action, plan.body, uid, images)
        else:
            await self.gateway.comment_bug(plan.bug_id, plan.body, uid, images)

    async def readback(self, plan: CommentPlan, record: JournalRecord) -> JsonObject | None:
        after = await self.gateway.bug(plan.bug_id)
        if after.id != plan.bug_id or business_fields(after) != plan.before_fields:
            return None
        old_ids = record.get("before_action_ids", list(plan.before_action_ids))
        candidates = [
            action
            for action in after.actions
            if action.id is not None
            and (
                action.id == plan.edit_action
                if plan.edit_action is not None
                else action.id not in old_ids
            )
            and action.action.casefold() == BugActionType.COMMENTED
            and action.actor.account == plan.actor
            and normalize_body(action.comment_text) == plan.body
        ]
        expected_ids = {item["id"] for item in record.get("uploaded", [])}
        if len(expected_ids) != len(plan.evidence):
            return None
        candidates = [action for action in candidates if set(action.image_file_ids) == expected_ids]
        candidates = [
            action
            for action in candidates
            if {item.id for item in after.attachments if f"action:{action.id}" in item.sources}
            == expected_ids
        ]
        if len(candidates) != 1:
            return None
        action = candidates[0]
        # Check stable file IDs, rendered references in this action and exact PNG contents.
        with TemporaryDirectory(prefix="zentao-verify-") as directory:
            for uploaded, evidence in zip(record.get("uploaded", []), plan.evidence, strict=True):
                file_id = uploaded["id"]
                # Legacy excludes editor images from bug.files; verify the real
                # image src in the target action and the exact downloaded bytes.
                path = Path(directory) / f"{file_id}.png"
                await self.gateway.download_file(file_id, "png", path)
                if hashlib.sha256(path.read_bytes()).hexdigest() != evidence.sha256:
                    return None
        return {
            "operation_id": record["operation_id"],
            "bug_id": plan.bug_id,
            "outcome": "verified",
            "action_id": action.id,
            "file_ids": [identifier for identifier in sorted(expected_ids)],
            "status": after.status,
            "business_fields_unchanged": True,
            "evidence_verification": "action_image_src_and_download_sha256",
        }

    async def apply(
        self, plan: CommentPlan | JsonObject, *, confirm: int | None = None
    ) -> JsonObject:
        self._supported()
        typed = plan if isinstance(plan, CommentPlan) else CommentPlan.model_validate(plan)
        document = (
            plan if isinstance(plan, dict) else parse_json_object(plan.model_dump(mode="json"))
        )
        expected = typed.bug_id if confirm is None else confirm
        if expected != typed.bug_id:
            raise CommandError(ErrorCode.CONFIRMATION_MISMATCH, "确认值必须与 Bug ID 一致")
        outcome = await self.pipeline.apply(self, typed, document)
        return outcome.result

    async def verify(self, target: JournalRecord | str) -> JsonObject:
        record = self._record(target)
        return (await self.pipeline.verify(self, record)).result

    async def resume(self, record: JournalRecord) -> JsonObject:
        return await self.apply(record["plan"])

    def _record(self, target: JournalRecord | str) -> JournalRecord:
        record = self.store.read(target) if isinstance(target, str) else target
        if record is None or record["operation"] not in self.operation:
            raise CommandError(OperationError.NOT_FOUND, "未找到当前范围内的备注操作")
        return record


__all__ = ["CommentWorkflow", "normalize_body"]
