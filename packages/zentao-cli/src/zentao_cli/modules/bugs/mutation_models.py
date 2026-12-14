"""Typed plans and operation-level capability discovery."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, JsonValue, model_validator

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.bugs.constants import (
    EVIDENCE_EXTENSION,
    MAX_EVIDENCE_BYTES,
    MAX_EVIDENCE_FILES,
)
from zentao_cli.modules.bugs.enums import BugOperation
from zentao_cli.platform.operations.workflow import MutationPlan


class EvidenceFile(DomainModel):
    path: str
    name: str
    size: int = Field(gt=0, le=MAX_EVIDENCE_BYTES)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    extension: Literal["png"] = EVIDENCE_EXTENSION


class CommentPlan(DomainModel):
    schema_version: Literal["zentao-cli.comment-plan/v1"] = "zentao-cli.comment-plan/v1"
    operation: Literal[BugOperation.COMMENT, BugOperation.COMMENT_EDIT] = BugOperation.COMMENT
    operation_id: UUID
    scope: str
    bug_id: int = Field(gt=0)
    body: str = Field(min_length=1)
    actor: str
    evidence: tuple[EvidenceFile, ...] = Field(default=(), max_length=MAX_EVIDENCE_FILES)
    before_fields: dict[str, JsonValue]
    before_action_ids: tuple[int, ...]
    edit_action: int | None = Field(default=None, gt=0)
    before_comment_digest: str | None = None

    @model_validator(mode="after")
    def validate_edit(self) -> CommentPlan:
        if (self.operation == BugOperation.COMMENT_EDIT) != (self.edit_action is not None):
            raise ValueError("备注操作类型与编辑目标不一致")
        if self.edit_action is not None and not self.before_comment_digest:
            raise ValueError("编辑备注必须包含原文摘要")
        return self


class BugAssignmentInput(DomainModel):
    """The exact ZenTao account to receive the Bug."""

    assigned_to: str = Field(min_length=1, max_length=255)

    @model_validator(mode="after")
    def validate_account(self) -> BugAssignmentInput:
        if self.assigned_to != self.assigned_to.strip() or any(
            character.isspace() for character in self.assigned_to
        ):
            raise ValueError("assigned_to 必须是稳定账号，不能包含空白字符")
        return self


class BugAssignmentPrecondition(DomainModel):
    """Frozen target state; only assigned_to may change during the operation."""

    bug_id: int = Field(gt=0)
    assigned_to: str = ""
    unchanged_fields: dict[str, JsonValue]


class BugAssignmentPlan(MutationPlan[BugAssignmentPrecondition]):
    schema_version: Literal["zentao-cli.bug-assign-plan/v1"] = (
        "zentao-cli.bug-assign-plan/v1"
    )
    operation: Literal[BugOperation.ASSIGN] = BugOperation.ASSIGN
    payload: BugAssignmentInput
