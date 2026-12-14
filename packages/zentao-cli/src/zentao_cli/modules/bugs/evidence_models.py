from pathlib import Path

from pydantic import Field, field_validator, model_validator

from zentao_cli.domain.access import BackendName, DomainModel
from zentao_cli.modules.bugs.enums import BugExportDirectory, BugExportDocument, BugExportSchema


class AttachmentFailure(DomainModel):
    id: int
    extension: str
    error_type: str
    message: str


class ExportedAttachment(DomainModel):
    """One CLI-owned attachment; retained bytes are not a fresh server observation."""

    id: int = Field(gt=0)
    extension: str = Field(pattern=r"^[a-zA-Z0-9]+$")
    title: str
    sources: tuple[str, ...] = ()
    content_type: str
    size: int = Field(ge=0)
    path: str
    retained: bool = False

    @field_validator("path")
    @classmethod
    def normalize_legacy_path(cls, value: str) -> str:
        """v7 originally used platform-native separators on Windows."""
        return value.replace("\\", "/")

    @model_validator(mode="after")
    def validate_owned_path(self) -> "ExportedAttachment":
        expected = f"{BugExportDirectory.ATTACHMENTS}/{self.id}.{self.extension}"
        if self.path != expected:
            raise ValueError("attachment path must match its file ID and extension")
        return self


class BugExportManifest(DomainModel):
    """Validated ownership inventory for a single CLI export generation."""

    schema_version: BugExportSchema = Field(alias="schema")
    bug_id: int = Field(gt=0)
    source: str
    backend: BackendName
    documents: tuple[BugExportDocument, ...]
    attachments: tuple[ExportedAttachment, ...] = ()
    attachment_failures: tuple[AttachmentFailure, ...] = ()


class ExportResult(DomainModel):
    bug_id: int
    output_dir: Path
    files: tuple[Path, ...]
    attachments: int = Field(ge=0)
    failed_attachments: tuple[AttachmentFailure, ...] = ()


class BatchFailure(DomainModel):
    bug_id: int
    error_type: str
    message: str


class BatchExportResult(DomainModel):
    succeeded: tuple[ExportResult, ...]
    failed: tuple[BatchFailure, ...]


__all__ = [
    "AttachmentFailure",
    "BatchExportResult",
    "BatchFailure",
    "BugExportManifest",
    "ExportedAttachment",
    "ExportResult",
]
