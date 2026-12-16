"""Build catalog models and deterministic user-input resolution."""

from __future__ import annotations

from pydantic import Field, model_validator

from zentao_cli.domain.access import DomainModel
from zentao_cli.domain.errors import CommandError, ErrorCode


class BuildReference(DomainModel):
    id: str
    name: str
    project_id: int | None = None
    product_id: int | None = None


class BuildSelection(BuildReference):
    input: str

    @classmethod
    def from_reference(cls, reference: BuildReference, value: str) -> BuildSelection:
        return cls(
            id=reference.id,
            name=reference.name,
            project_id=reference.project_id,
            product_id=reference.product_id,
            input=value,
        )


class BuildQuery(DomainModel):
    project_id: int | None = Field(default=None, gt=0)
    product_id: int | None = Field(default=None, gt=0)
    search: str | None = None

    @model_validator(mode="after")
    def validate_scope(self) -> BuildQuery:
        if (self.project_id is None) == (self.product_id is None):
            raise ValueError("project_id 与 product_id 必须且只能指定一个")
        return self


def _dump(build: BuildReference) -> dict[str, object]:
    return build.model_dump(mode="json")


def resolve_build(value: str, allowed: tuple[BuildReference, ...]) -> BuildSelection:
    """Resolve an exact ID or unique full display name without fuzzy guessing."""

    requested = value.strip()
    if requested.casefold() == "trunk":
        existing = next((item for item in allowed if item.id == "trunk"), None)
        reference = existing or BuildReference(id="trunk", name="trunk")
        return BuildSelection.from_reference(reference, value)

    by_id = [item for item in allowed if item.id == requested]
    if len(by_id) == 1:
        return BuildSelection.from_reference(by_id[0], value)

    folded = requested.casefold()
    by_name = [item for item in allowed if item.name.strip().casefold() == folded]
    if len(by_name) == 1:
        return BuildSelection.from_reference(by_name[0], value)
    if len(by_name) > 1:
        raise CommandError(
            ErrorCode.BUILD_AMBIGUOUS,
            "版本显示名对应多个候选，请改用 Build ID",
            details={"build": value, "candidates": [_dump(item) for item in by_name]},
        )
    raise CommandError(
        ErrorCode.BUILD_NOT_ALLOWED,
        "指定解决版本不在当前 Bug 的允许列表中",
        details={"build": value, "allowed_builds": [_dump(item) for item in allowed]},
    )


__all__ = [
    "BuildQuery",
    "BuildReference",
    "BuildSelection",
    "resolve_build",
]
