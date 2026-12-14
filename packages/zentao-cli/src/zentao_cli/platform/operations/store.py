"""Private local operation journal, isolated by server/account and guarded by a lock."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from filelock import FileLock
from pydantic import ValidationError

from zentao_cli.adapters.files import write_json_atomic
from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationJournal,
    OperationState,
)
from zentao_cli.security import sanitize_external


class OperationStore:
    def __init__(self, root: Path, scope: str) -> None:
        self.scope = scope
        self.root = root / content_digest(scope)[:24]

    def _path(self, operation_id: str) -> Path:
        return self.root / f"{UUID(operation_id)}.json"

    def lock(self, operation_id: str) -> FileLock:
        self.root.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self._path(operation_id)) + ".lock", timeout=0)

    def read(self, operation_id: str) -> JournalRecord | None:
        path = self._path(operation_id)
        if not path.exists():
            return None
        try:
            value = OperationJournal.model_validate_json(
                path.read_text(encoding="utf-8")
            ).serialized()
        except (ValidationError, json.JSONDecodeError) as error:
            raise CommandError(OperationError.INVALID_RECORD, "操作记录结构或状态无效") from error
        if value.get("scope") != self.scope or value.get("operation_id") != str(UUID(operation_id)):
            raise CommandError(OperationError.SCOPE_MISMATCH, "操作记录与当前身份不匹配")
        if content_digest(value["plan"]) != value["plan_digest"]:
            raise CommandError(OperationError.INPUT_CHANGED, "操作记录中的计划校验失败")
        return value

    def save(self, record: JournalRecord) -> None:
        validated = OperationJournal.model_validate(record).serialized()
        write_json_atomic(self._path(validated["operation_id"]), validated, overwrite=True)

    def create(self, operation_id: str, operation: str, plan: JsonObject) -> JournalRecord:
        if sanitize_external(plan) != plan:
            raise CommandError(
                OperationError.INVALID_PLAN, "计划包含需要脱敏的字段，不能安全保存为可执行记录"
            )
        existing = self.read(operation_id)
        digest = content_digest(plan)
        if existing:
            if existing["plan_digest"] != digest or existing["operation"] != operation:
                raise CommandError(OperationError.INPUT_CHANGED, "同一操作 ID 的计划已变化")
            return existing
        record: JournalRecord = {
            "operation_id": operation_id,
            "operation": operation,
            "scope": self.scope,
            "plan": plan,
            "plan_digest": digest,
            "state": OperationState.PLANNED,
            "steps": {},
        }
        self.save(record)
        return record
