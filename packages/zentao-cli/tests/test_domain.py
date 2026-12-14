from __future__ import annotations

import pytest
from pydantic import ValidationError

from zentao_cli.domain import BackendCapabilities, CommandError, CommandResult
from zentao_cli.modules.bugs.resolution_models import (
    Resolution,
    ResolveIntent,
    ResolveMode,
    build_resolve_plan,
)
from zentao_cli.modules.catalog.builds import BuildQuery, BuildReference


def test_command_result_builds_stable_success_envelope() -> None:
    result = CommandResult.success(
        "bugs.list",
        {"bugs": [{"id": 7}]},
        profile="company",
        backend="legacy",
    )

    assert result.model_dump(mode="json", exclude_none=True) == {
        "schema": "zentao-cli.response/v2",
        "ok": True,
        "command": "bugs.list",
        "data": {"bugs": [{"id": 7}]},
        "meta": {"profile": "company", "backend": "legacy"},
    }


def test_command_error_has_stable_agent_correctable_fields() -> None:
    error = CommandError(
        code="BUILD_REQUIRED",
        message="fixed 解决方案必须指定解决版本",
        retryable=False,
        details={"allowed_builds": ["trunk"]},
    )
    result = CommandResult.failure("bugs.resolve", error, profile="company")

    assert result.ok is False
    assert result.error == error.payload()
    assert result.data is None


def test_backend_capabilities_are_explicit_per_port() -> None:
    capabilities = BackendCapabilities(
        identity=True,
        catalog=True,
        bug_read=True,
        file_read=True,
        bug_workflow=False,
        raw_read=True,
        build_catalog=True,
    )

    assert capabilities.model_dump() == {
        "identity": True,
        "catalog": True,
        "bug_read": True,
        "file_read": True,
        "bug_workflow": False,
        "raw_read": True,
        "build_catalog": True,
    }


def test_build_query_requires_exactly_one_catalog_scope() -> None:
    assert BuildQuery(project_id=494).project_id == 494
    assert BuildQuery(product_id=62).product_id == 62
    with pytest.raises(ValidationError):
        BuildQuery()
    with pytest.raises(ValidationError):
        BuildQuery(project_id=494, product_id=62)


def test_fixed_resolution_plan_accepts_trunk_build() -> None:
    plan = build_resolve_plan(
        ResolveIntent(
            bug_id=70455,
            mode=ResolveMode.PLAN,
            resolution=Resolution.FIXED,
            build="trunk",
            comment="修复完成",
        ),
        allowed_builds=(
            BuildReference(id="trunk", name="trunk", project_id=494),
            BuildReference(id="42", name="v1.1.1", project_id=494),
        ),
    )

    assert plan.bug_id == 70455
    assert plan.payload == {
        "resolution": "fixed",
        "resolvedBuild": "trunk",
        "assignedTo": "",
        "comment": "修复完成",
    }
    assert plan.confirmation_required is False
    assert plan.build is not None
    assert plan.build.model_dump() == {
        "input": "trunk",
        "id": "trunk",
        "name": "trunk",
        "project_id": 494,
        "product_id": None,
    }


def test_fixed_resolution_plan_resolves_unique_display_name_to_id() -> None:
    plan = build_resolve_plan(
        ResolveIntent(
            bug_id=70455,
            mode=ResolveMode.PLAN,
            resolution=Resolution.FIXED,
            build=" V1.1.1 ",
        ),
        allowed_builds=(BuildReference(id="296", name="v1.1.1", project_id=494),),
    )

    assert plan.payload["resolvedBuild"] == "296"
    assert plan.build is not None and plan.build.name == "v1.1.1"


def test_fixed_resolution_requires_build_with_allowed_values() -> None:
    with pytest.raises(CommandError) as raised:
        build_resolve_plan(
            ResolveIntent(
                bug_id=70455,
                mode=ResolveMode.PLAN,
                resolution=Resolution.FIXED,
            ),
            allowed_builds=(BuildReference(id="trunk", name="trunk"),),
        )

    assert raised.value.code == "BUILD_REQUIRED"
    assert raised.value.details == {
        "allowed_builds": [
            {
                "id": "trunk",
                "name": "trunk",
                "project_id": None,
                "product_id": None,
            }
        ]
    }


def test_fixed_resolution_rejects_unknown_build() -> None:
    with pytest.raises(CommandError) as raised:
        build_resolve_plan(
            ResolveIntent(
                bug_id=70455,
                mode=ResolveMode.PLAN,
                resolution=Resolution.FIXED,
                build="missing",
            ),
            allowed_builds=(BuildReference(id="42", name="v1.1.1"),),
        )

    assert raised.value.code == "BUILD_NOT_ALLOWED"
    assert raised.value.details["build"] == "missing"
    assert raised.value.details["allowed_builds"][0]["id"] == "42"


def test_fixed_resolution_rejects_ambiguous_display_name() -> None:
    builds = (
        BuildReference(id="296", name="v1.1.1", project_id=494),
        BuildReference(id="301", name="V1.1.1", project_id=518),
    )

    with pytest.raises(CommandError) as raised:
        build_resolve_plan(
            ResolveIntent(
                bug_id=70455,
                mode=ResolveMode.PLAN,
                resolution=Resolution.FIXED,
                build="v1.1.1",
            ),
            allowed_builds=builds,
        )

    assert raised.value.code == "BUILD_AMBIGUOUS"
    assert [item["id"] for item in raised.value.details["candidates"]] == ["296", "301"]


def test_duplicate_resolution_requires_duplicate_bug() -> None:
    with pytest.raises(CommandError) as raised:
        build_resolve_plan(
            ResolveIntent(
                bug_id=70455,
                mode=ResolveMode.PLAN,
                resolution=Resolution.DUPLICATE,
            )
        )

    assert raised.value.code == "DUPLICATE_BUG_REQUIRED"


def test_resolve_intent_rejects_irrelevant_duplicate_bug() -> None:
    with pytest.raises(ValidationError):
        ResolveIntent(
            bug_id=70455,
            mode=ResolveMode.PLAN,
            resolution=Resolution.BY_DESIGN,
            duplicate_bug=70111,
        )


def test_apply_plan_requires_matching_confirmation() -> None:
    with pytest.raises(CommandError) as raised:
        build_resolve_plan(
            ResolveIntent(
                bug_id=70455,
                mode=ResolveMode.APPLY,
                resolution=Resolution.FIXED,
                build="trunk",
                confirm=70454,
            )
        )

    assert raised.value.code == "CONFIRMATION_MISMATCH"
    assert raised.value.details == {"expected": 70455, "received": 70454}


def test_inspect_rejects_mutation_arguments() -> None:
    with pytest.raises(ValidationError):
        ResolveIntent(
            bug_id=70455,
            mode=ResolveMode.INSPECT,
            resolution=Resolution.FIXED,
            build="trunk",
        )
