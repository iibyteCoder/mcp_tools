from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from zentao_cli.adapters.gateway import ZentaoGateway as ZentaoClient
from zentao_cli.adapters.probe import probe
from zentao_cli.domain import Profile
from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.bugs.evidence import export_bug
from zentao_cli.modules.bugs.models import BugQuery
from zentao_cli.modules.catalog.adapters import CatalogGateway
from zentao_cli.modules.catalog.builds import BuildQuery


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        pytest.fail(f"真实 E2E 测试需要环境变量 {name}")
    return value


@pytest.fixture(scope="module")
def live_profile() -> Profile:
    return Profile(
        name="e2e",
        base_url=_required("ZENTAO_E2E_BASE_URL"),
        account=_required("ZENTAO_E2E_ACCOUNT"),
        backend="legacy",
        timeout=40,
        verify_tls=True,
    )


@pytest.fixture(scope="module")
def live_password() -> str:
    return _required("ZENTAO_E2E_PASSWORD")


def _resolve_cli() -> list[str]:
    installed = shutil.which("zentao-cli")
    if installed:
        return [installed]
    if os.environ.get("CLI_ANYTHING_FORCE_INSTALLED") == "1":
        raise RuntimeError("zentao-cli is not installed on PATH")
    return [sys.executable, "-m", "zentao_cli"]


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_probe(live_profile: Profile) -> None:
    result = await probe(live_profile)
    assert result.reachable is True
    assert result.backend == "legacy"
    assert result.version


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_authentication_and_identity(live_profile: Profile, live_password: str) -> None:
    async with ZentaoClient(live_profile, live_password) as client:
        data = await client.me()
    assert data.account == live_profile.account
    assert set(data.model_dump()) == {"id", "account", "display_name"}


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_catalogs_and_assigned_bug_inventory(
    live_profile: Profile, live_password: str
) -> None:
    async with ZentaoClient(live_profile, live_password) as client:
        projects = await CatalogGateway(client).projects()
        products = await CatalogGateway(client).products()
        bugs = await BugGateway(client).bugs(BugQuery(page_size=100))
        project_id = next(bug.project_id for bug in bugs if bug.project_id is not None)
        builds = await CatalogGateway(client).builds(BuildQuery(project_id=project_id))
    assert projects and products and bugs
    assert all(build.id and build.name for build in builds)
    assert all(bug.id > 0 for bug in bugs)
    assert {bug.status for bug in bugs} <= {"active", "resolved", "closed"}


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_bug_detail_and_bounded_batch(live_profile: Profile, live_password: str) -> None:
    async with ZentaoClient(live_profile, live_password, concurrency=4) as client:
        bugs = await BugGateway(client).bugs(BugQuery(page_size=4, limit=4))
        details = await BugGateway(client).bug_details(tuple(bug.id for bug in bugs))
    assert [detail.id for detail in details] == [bug.id for bug in bugs]
    assert all(isinstance(detail.actions, tuple) for detail in details)


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_export_via_cli(
    live_profile: Profile, live_password: str, tmp_path: Path
) -> None:
    async with ZentaoClient(live_profile, live_password) as client:
        bugs = await BugGateway(client).bugs(BugQuery(page_size=100))
        details = await BugGateway(client).bug_details(tuple(bug.id for bug in bugs[:30]))
        candidate = next(detail for detail in details if detail.attachments)
        direct = await export_bug(client, candidate.id, tmp_path / "direct")
    manifest = json.loads((direct.output_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema"] == "zentao-bug-export/v7"
    assert (direct.output_dir / "README.md").is_file()
    assert (direct.output_dir / "description.md").is_file()
    assert (direct.output_dir / "timeline.md").is_file()
    assert (direct.output_dir / "metadata.json").is_file()
    assert (direct.output_dir / "raw.json").is_file()
    assert manifest["attachments"]
    for attachment in manifest["attachments"]:
        assert (direct.output_dir / attachment["path"]).stat().st_size > 0

    cli_output = tmp_path / "subprocess"
    env = {**os.environ, "ZENTAO_PASSWORD": live_password}
    result = subprocess.run(
        _resolve_cli()
        + [
            "--base-url",
            live_profile.base_url,
            "--account",
            live_profile.account,
            "--backend",
            "legacy",
            "--json",
            "qa",
            "bug",
            "export",
            str(candidate.id),
            "--output",
            str(cli_output),
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    payload = json.loads(result.stdout)
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["data"]["succeeded"] == 1
    assert Path(payload["data"]["root"], str(candidate.id), "manifest.json").is_file()


@pytest.mark.live
def test_live_doctor_via_cli(live_profile: Profile, live_password: str) -> None:
    env = {**os.environ, "ZENTAO_PASSWORD": live_password}
    result = subprocess.run(
        _resolve_cli()
        + [
            "--base-url",
            live_profile.base_url,
            "--account",
            live_profile.account,
            "--backend",
            "legacy",
            "--json",
            "system",
            "doctor",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )
    payload = json.loads(result.stdout)
    assert payload["data"]["authenticated"] is True
    assert payload["data"]["capabilities"]["bug_workflow"] is True
    assert payload["data"]["credentials"] == {
        "available": True,
        "source": "environment",
    }
    assert set(payload["data"]["identity"]) == {"id", "account", "display_name"}
    assert set(payload["data"]["timings_ms"]) == {
        "configuration",
        "credentials",
        "connect",
        "server",
        "identity",
        "total",
    }


@pytest.mark.live
@pytest.mark.asyncio
async def test_live_resolution_inspect_and_plan_are_read_only(
    live_profile: Profile, live_password: str
) -> None:
    async with ZentaoClient(live_profile, live_password) as client:
        bugs = await BugGateway(client).bugs(BugQuery(page_size=100, limit=100))
    candidate = next(bug for bug in bugs if bug.status == "active")
    env = {**os.environ, "ZENTAO_PASSWORD": live_password}
    common = [
        *_resolve_cli(),
        "--base-url",
        live_profile.base_url,
        "--account",
        live_profile.account,
        "--backend",
        "legacy",
        "--json",
        "qa",
        "bug",
        "resolve",
        str(candidate.id),
    ]

    inspected = subprocess.run(
        [*common, "--inspect"], capture_output=True, text=True, check=True, env=env
    )
    planned = subprocess.run(
        [
            *common,
            "--plan",
            "--resolution",
            "postponed",
            "--comment",
            "zentao-cli read-only E2E plan",
        ],
        capture_output=True,
        text=True,
        check=True,
        env=env,
    )

    assert json.loads(inspected.stdout)["data"]["status"] == "active"
    assert json.loads(planned.stdout)["data"]["plan"]["payload"]["resolution"] == "postponed"
