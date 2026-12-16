"""Stable bug read models and projections."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from pydantic import Field, model_validator

from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.limits import DEFAULT_PAGE_SIZE, MAX_PAGE_SIZE
from zentao_cli.modules.catalog.models import EntityReference, PersonReference


class BugScope(StrEnum):
    MINE = "mine"
    PROJECT = "project"
    PRODUCT = "product"


class BugStatus(StrEnum):
    ALL = "all"
    ACTIVE = "active"
    RESOLVED = "resolved"
    CLOSED = "closed"


class BugQuery(DomainModel):
    scope: BugScope = BugScope.MINE
    project_ids: tuple[int, ...] = ()
    product_ids: tuple[int, ...] = ()
    statuses: tuple[BugStatus, ...] = (BugStatus.ALL,)
    assigned_to: str | None = None
    keywords: str | None = None
    order_by: str = "id_desc"
    page_size: int = Field(default=DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE)
    limit: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def validate_scope(self) -> BugQuery:
        if self.scope is BugScope.PROJECT and not self.project_ids:
            raise ValueError("项目范围查询至少需要一个 project_id")
        if self.scope is BugScope.PRODUCT and not self.product_ids:
            raise ValueError("产品范围查询至少需要一个 product_id")
        if self.scope is BugScope.MINE and (self.project_ids or self.product_ids):
            raise ValueError("mine 范围不能同时指定项目或产品")
        return self


class BugSummary(DomainModel):
    id: int
    title: str
    status: str = ""
    project_id: int | None = None
    product_id: int | None = None
    assigned_to: str | None = None
    severity: int | None = None
    priority: int | None = None
    opened_by: str | None = None


class HistoryChange(DomainModel):
    id: int | None = None
    action_id: int | None = None
    field: str = ""
    old: str = ""
    new: str = ""
    old_display: str = ""
    new_display: str = ""
    diff: str = ""
    raw: Mapping[str, Any] = Field(default_factory=dict)


class BugAction(DomainModel):
    id: int | None = None
    action: str = ""
    action_label: str = ""
    actor: PersonReference = Field(default_factory=PersonReference)
    date: str = ""
    comment_html: str = ""
    comment_text: str = ""
    comment_markdown: str = ""
    image_file_ids: tuple[int, ...] = ()
    extra: str = ""
    extra_text: str = ""
    target: PersonReference | None = None
    histories: tuple[HistoryChange, ...] = ()
    raw: Mapping[str, Any] = Field(default_factory=dict)


class AttachmentReference(DomainModel):
    id: int
    extension: str
    title: str = ""
    size: int | None = None
    added_by: PersonReference | None = None
    added_date: str = ""
    web_path: str = ""
    sources: tuple[str, ...] = ()
    raw: Mapping[str, Any] = Field(default_factory=dict)


class BugContext(DomainModel):
    product: EntityReference | None = None
    project: EntityReference | None = None
    branch: EntityReference | None = None
    module: EntityReference | None = None
    module_path: tuple[EntityReference, ...] = ()
    plan: EntityReference | None = None
    story: EntityReference | None = None
    task: EntityReference | None = None
    opened_builds: tuple[EntityReference, ...] = ()
    resolved_build: EntityReference | None = None


class BugLifecycle(DomainModel):
    opened_by: PersonReference | None = None
    opened_date: str = ""
    assigned_to: PersonReference | None = None
    assigned_date: str = ""
    resolved_by: PersonReference | None = None
    resolved_date: str = ""
    closed_by: PersonReference | None = None
    closed_date: str = ""
    last_edited_by: PersonReference | None = None
    last_edited_date: str = ""


class BugCounts(DomainModel):
    actions: int = Field(ge=0)
    comments: int = Field(ge=0)
    history_changes: int = Field(ge=0)
    attachments: int = Field(ge=0)


class BugMetadata(DomainModel):
    id: int
    title: str
    status: str = ""
    severity: int | None = None
    priority: int | None = None
    bug_type: str = ""
    context: BugContext
    lifecycle: BugLifecycle
    attachments: tuple[AttachmentReference, ...] = ()
    counts: BugCounts


class BugDetail(DomainModel):
    id: int
    title: str
    status: str = ""
    severity: int | None = None
    priority: int | None = None
    bug_type: str = ""
    steps: str = ""
    steps_text: str = ""
    steps_markdown: str = ""
    context: BugContext = Field(default_factory=BugContext)
    lifecycle: BugLifecycle = Field(default_factory=BugLifecycle)
    attachments: tuple[AttachmentReference, ...] = ()
    actions: tuple[BugAction, ...] = ()
    fields: Mapping[str, Any] = Field(default_factory=dict)
    raw: Mapping[str, Any]

    def structured(self) -> dict[str, Any]:
        return self.model_dump(
            mode="json",
            exclude={
                "raw": True,
                "fields": True,
                "actions": {"__all__": {"raw": True, "histories": {"__all__": {"raw": True}}}},
                "attachments": {"__all__": {"raw": True}},
            },
        )

    def metadata(self) -> BugMetadata:
        return BugMetadata(
            id=self.id,
            title=self.title,
            status=self.status,
            severity=self.severity,
            priority=self.priority,
            bug_type=self.bug_type,
            context=self.context,
            lifecycle=self.lifecycle,
            attachments=self.attachments,
            counts=BugCounts(
                actions=len(self.actions),
                comments=sum(bool(action.comment_text) for action in self.actions),
                history_changes=sum(len(action.histories) for action in self.actions),
                attachments=len(self.attachments),
            ),
        )


class Page(DomainModel):
    items: tuple[BugSummary, ...]
    page: int = Field(ge=1)
    page_size: int = Field(ge=1)
    total: int | None = Field(default=None, ge=0)
    has_more: bool


__all__ = [
    "AttachmentReference",
    "BugAction",
    "BugContext",
    "BugCounts",
    "BugDetail",
    "BugLifecycle",
    "BugMetadata",
    "BugQuery",
    "BugScope",
    "BugStatus",
    "BugSummary",
    "HistoryChange",
    "Page",
]
