"""File and evidence export result models."""

from pathlib import Path

from pydantic import Field

from .access import DomainModel


class DownloadResult(DomainModel):
    path: Path
    size: int = Field(ge=0)
    content_type: str
