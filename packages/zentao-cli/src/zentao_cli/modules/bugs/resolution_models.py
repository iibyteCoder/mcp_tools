"""Bug resolution intent validation and deterministic planning."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator

from zentao_cli.domain.errors import CommandError, ErrorCode
from zentao_cli.modules.bugs.enums import BugVendorField
from zentao_cli.modules.catalog.builds import BuildReference, BuildSelection, resolve_build


class ResolveMode(StrEnum):
    # `apply` was removed: it never reached the journal (no persisted plan has
    # it), and the CLI authorizes writes through `--execute` / `--plan-out` +
    # `ops apply` instead.
    INSPECT = "inspect"
    PLAN = "plan"


class Resolution(StrEnum):
    FIXED = "fixed"
    BY_DESIGN = "bydesign"
    DUPLICATE = "duplicate"
    EXTERNAL = "external"
    NOT_REPRO = "notrepro"
    POSTPONED = "postponed"
    WILL_NOT_FIX = "willnotfix"


class ResolveIntent(BaseModel):
    # Older resolve journals carry retired keys; unknown keys are ignored so
    # those records stay readable without reintroducing fields nothing reads.
    model_config = ConfigDict(frozen=True)

    bug_id: int = Field(gt=0)
    mode: ResolveMode
    resolution: Resolution | None = None
    build: str | None = None
    duplicate_bug: int | None = Field(default=None, gt=0)
    assigned_to: str = ""
    comment: str = ""

    @model_validator(mode="after")
    def validate_relevant_fields(self) -> ResolveIntent:
        if self.mode is ResolveMode.INSPECT and any(
            (
                self.resolution is not None,
                self.build is not None,
                self.duplicate_bug is not None,
                bool(self.assigned_to),
                bool(self.comment),
            )
        ):
            raise ValueError("inspect 模式不接受任何解决参数")
        if self.mode is not ResolveMode.INSPECT and self.resolution is None:
            raise ValueError("plan/apply 模式必须指定 resolution")
        if self.resolution is not Resolution.FIXED and self.build is not None:
            raise ValueError("只有 fixed 解决方案可以指定 build")
        if self.resolution is not Resolution.DUPLICATE and self.duplicate_bug is not None:
            raise ValueError("只有 duplicate 解决方案可以指定 duplicate_bug")
        return self


class ResolvePlan(BaseModel):
    # Older frozen plans carry retired keys; unknown keys are ignored so those
    # records stay readable without reintroducing fields nothing reads.
    model_config = ConfigDict(frozen=True)

    bug_id: int
    mode: ResolveMode
    payload: dict[str, str]
    build: BuildSelection | None = None


def build_resolve_plan(
    intent: ResolveIntent, *, allowed_builds: tuple[BuildReference, ...] = ()
) -> ResolvePlan:
    if intent.mode is ResolveMode.INSPECT:
        return ResolvePlan(
            bug_id=intent.bug_id,
            mode=intent.mode,
            payload={},
        )
    if intent.resolution is Resolution.FIXED and not intent.build:
        raise CommandError(
            ErrorCode.BUILD_REQUIRED,
            "fixed 解决方案必须指定解决版本",
            details={"allowed_builds": [item.model_dump(mode="json") for item in allowed_builds]},
        )
    selected_build = (
        resolve_build(intent.build, allowed_builds)
        if intent.resolution is Resolution.FIXED and intent.build
        else None
    )
    if intent.resolution is Resolution.DUPLICATE and intent.duplicate_bug is None:
        raise CommandError(
            ErrorCode.DUPLICATE_BUG_REQUIRED,
            "duplicate 解决方案必须指定重复 Bug",
        )
    assert intent.resolution is not None
    payload: dict[str, str] = {
        "resolution": intent.resolution.value,
        BugVendorField.ASSIGNED_TO.value: intent.assigned_to,
        "comment": intent.comment,
    }
    if intent.resolution is Resolution.FIXED:
        assert intent.build is not None
        assert selected_build is not None
        payload["resolvedBuild"] = selected_build.id
    if intent.resolution is Resolution.DUPLICATE:
        assert intent.duplicate_bug is not None
        payload["duplicateBug"] = str(intent.duplicate_bug)
    return ResolvePlan(
        bug_id=intent.bug_id,
        mode=intent.mode,
        payload=payload,
        build=selected_build,
    )


__all__ = ["Resolution", "ResolveIntent", "ResolveMode", "ResolvePlan", "build_resolve_plan"]
