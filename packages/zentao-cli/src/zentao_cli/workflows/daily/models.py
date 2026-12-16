"""Typed daily reports preserve exact recorded hours and scope completeness."""

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Literal

from pydantic import Field

from zentao_cli.domain.access import DomainModel
from zentao_cli.modules.efforts.models import Effort


class Coverage(StrEnum):
    EXPLICIT_SCOPE = "explicit-scope"
    VISIBLE_PROJECTS = "visible-projects"


class ExportFormat(StrEnum):
    MARKDOWN = "markdown"
    JSON = "json"


class DailyOperation(StrEnum):
    SHOW = "daily.show"
    EXPORT = "daily.export"


class FailureKind(StrEnum):
    PROJECT = "project"
    TASK = "task"


class DailyError(StrEnum):
    # Namespaced per module, but the wire string is shared with tasks and
    # efforts; keep all three identical.
    READ_LIMIT_EXCEEDED = "READ_LIMIT_EXCEEDED"
    READ_TRUNCATED = "READ_TRUNCATED"
    READ_FAILED = "READ_FAILED"
    INVALID_FORMAT = "INVALID_FORMAT"
    OUTPUT_EXISTS = "OUTPUT_EXISTS"


class DailyEntry(Effort):
    task_name: str = ""


class DailyFailure(DomainModel):
    kind: FailureKind
    id: int = Field(gt=0)
    code: str = Field(min_length=1)


class DailyReport(DomainModel):
    work_date: date
    account: str = Field(min_length=1)
    task_ids: tuple[int, ...]
    project_ids: tuple[int, ...]
    hours: Decimal = Field(ge=0, allow_inf_nan=False)
    items: tuple[DailyEntry, ...]
    coverage: Coverage
    complete: bool
    failures: tuple[DailyFailure, ...]
    remaining_is_additive: Literal[False] = False


class DailyExportResult(DomainModel):
    output: str
    count: int = Field(ge=0)
    hours: Decimal = Field(ge=0, allow_inf_nan=False)
    complete: bool
    failures: tuple[DailyFailure, ...]
