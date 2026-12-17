from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import click
import httpx
from click.testing import CliRunner

from zentao_cli.adapters.config import CredentialSource, ResolvedCredential
from zentao_cli.application.access import AccessService, authentication_report
from zentao_cli.application.profiles import ProfileService
from zentao_cli.domain import (
    AuthenticationState,
    BackendCapabilities,
    BackendState,
    CommandError,
    CommandResult,
    IdentitySummary,
    ProbeResult,
    Profile,
    SessionExpiredError,
)
from zentao_cli.domain.access import AuthenticationMethod
from zentao_cli.modules.bugs.models import BugSummary
from zentao_cli.modules.catalog.builds import BuildReference
from zentao_cli.platform.raw import RawResult
from zentao_cli.presentation.cli import cli
from zentao_cli.presentation.errors import map_error
from zentao_cli.presentation.output import emit_result


def test_root_without_arguments_shows_help_instead_of_repl() -> None:
    result = CliRunner().invoke(cli, [])

    assert result.exit_code == 0
    assert "Usage:" in result.output
    assert "system" in result.output
    assert "debug" in result.output


def test_config_show_uses_response_v2_envelope(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("ZENTAO_CONFIG_DIR", str(tmp_path))
    result = CliRunner().invoke(
        cli,
        [
            "--base-url",
            "http://zentao.test/zentao",
            "--account",
            "tester",
            "--json",
            "system",
            "profile",
            "show",
        ],
    )

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["ok"] is True
    assert payload["command"] == "system.profile.show"
    assert payload["meta"] == {"profile": "default"}
    assert payload["data"]["base_url"] == "http://zentao.test/zentao"


def test_config_list_replaces_profiles() -> None:
    runner = CliRunner()

    assert runner.invoke(cli, ["system", "profile", "list"]).exit_code == 0
    assert runner.invoke(cli, ["system", "profile", "profiles"]).exit_code != 0


def test_files_download_replaces_get() -> None:
    help_result = CliRunner().invoke(cli, ["system", "file", "--help"])

    assert help_result.exit_code == 0
    assert "download" in help_result.output
    assert " get" not in help_result.output


def test_raw_get_defaults_to_summary_and_writes_full_utf8_atomically(tmp_path, monkeypatch) -> None:
    calls: list[tuple[str, tuple[str, ...], int | None]] = []

    class Application:
        backend_name = "legacy"

        async def raw_get(self, path, params, *, view, pointers, max_bytes):
            del path, params
            calls.append((view, pointers, max_bytes))
            if view == "summary":
                return RawResult(vendor={"type": "object", "keys": ["builds"], "count": 1})
            return RawResult(vendor={"builds": {"296": "版本一"}})

    class Runtime:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self):
            application = Application()
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name=application.backend_name,
                raw=SimpleNamespace(get=getattr(application, "raw_get", None)),
                catalog=SimpleNamespace(builds=getattr(application, "builds", None)),
                bugs=SimpleNamespace(
                    resolve=getattr(application, "resolve", None),
                    plan_resolution=getattr(application, "resolve", None),
                    iter=getattr(application, "iter_bugs", None),
                ),
                bug_ops=SimpleNamespace(
                    assignment=SimpleNamespace(plan=getattr(application, "plan_assignment", None)),
                    resolution=SimpleNamespace(
                        inspect=getattr(application, "resolve", None),
                        plan=getattr(application, "resolve", None),
                    ),
                    comment=SimpleNamespace(
                        inspect=getattr(application, "comment_inspect", None),
                        plan_document=getattr(application, "comment_plan", None),
                    ),
                ),
            )

        async def __aexit__(self, *args) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    runner = CliRunner()
    summary = runner.invoke(cli, ["--json", "debug", "raw", "get", "project.build.json"])
    output = tmp_path / "debug.raw.json"
    written = runner.invoke(
        cli,
        ["--json", "debug", "raw", "get", "project.build.json", "--output", str(output)],
    )

    assert summary.exit_code == 0
    assert json.loads(summary.output)["data"]["vendor"]["type"] == "object"
    assert written.exit_code == 0
    assert json.loads(written.output)["data"]["output"] == str(output.resolve())
    assert json.loads(output.read_text(encoding="utf-8"))["data"]["builds"]["296"] == "版本一"
    assert calls == [("summary", (), 262144), ("full", (), None)]


def test_usage_error_uses_stable_error_envelope() -> None:
    result = CliRunner().invoke(cli, ["--json", "qa", "bug", "show", "7", "--view", "unknown"])

    assert result.exit_code == 2
    payload = json.loads(result.output)
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["ok"] is False
    assert payload["command"] == "qa.bug.show"
    assert payload["error"]["code"] == "USAGE_ERROR"
    assert payload["error"]["retryable"] is False


def test_profile_failure_before_dispatch_uses_stable_error_envelope() -> None:
    result = CliRunner().invoke(
        cli,
        ["--json", "--base-url", "ftp://invalid.example", "system", "profile", "show"],
    )

    assert result.exit_code == 2
    payload = json.loads(result.output)
    assert payload["schema"] == "zentao-cli.response/v2"
    assert payload["command"] == "system.profile.show"
    assert payload["error"]["code"] == "CONFIGURATION_ERROR"


def test_expired_session_has_stable_recovery_contract() -> None:
    mapped = map_error(SessionExpiredError("禅道身份已过期"))

    assert mapped.code == "SESSION_EXPIRED"
    assert mapped.exit_code == 3
    assert mapped.retryable is False
    assert mapped.details == {"recovery": "run_auth_check_or_auth_store"}


def test_unparseable_client_url_is_reported_as_configuration() -> None:
    mapped = map_error(httpx.InvalidURL("Invalid port: ':1'"))

    assert mapped.code == "CONFIGURATION_ERROR"
    assert mapped.exit_code == 2
    assert "代理环境变量" in mapped.message


def test_target_command_tree_has_no_legacy_aliases() -> None:
    assert set(cli.commands) == {
        "system",
        "qa",
        "project",
        "product",
        "org",
        "debug",
        "ops",
        "work",
    }
    assert set(cli.commands["system"].commands["profile"].commands) == {
        "list",
        "show",
        "set",
        "path",
    }
    assert set(cli.commands["qa"].commands["bug"].commands) == {
        "list",
        "show",
        "export",
        "options",
        "create",
        "assign",
        "resolve",
        "comment",
    }
    assert set(cli.commands["system"].commands["file"].commands) == {"download"}
    assert set(cli.commands["project"].commands["build"].commands) == {"list"}


def test_builds_list_requires_one_scope_and_returns_stable_catalog(monkeypatch) -> None:
    class Application:
        backend_name = "legacy"

        async def builds(self, query):
            return (
                BuildReference(
                    id="296",
                    name="v1.1.1",
                    project_id=query.project_id,
                    product_id=query.product_id,
                ),
            )

    class Runtime:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self):
            application = Application()
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name=application.backend_name,
                raw=SimpleNamespace(get=getattr(application, "raw_get", None)),
                catalog=SimpleNamespace(builds=getattr(application, "builds", None)),
                bugs=SimpleNamespace(
                    resolve=getattr(application, "resolve", None),
                    plan_resolution=getattr(application, "resolve", None),
                    iter=getattr(application, "iter_bugs", None),
                ),
                bug_ops=SimpleNamespace(
                    assignment=SimpleNamespace(plan=getattr(application, "plan_assignment", None)),
                    resolution=SimpleNamespace(
                        inspect=getattr(application, "resolve", None),
                        plan=getattr(application, "resolve", None),
                    ),
                    comment=SimpleNamespace(
                        inspect=getattr(application, "comment_inspect", None),
                        plan_document=getattr(application, "comment_plan", None),
                    ),
                ),
            )

        async def __aexit__(self, *args) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    runner = CliRunner()

    invalid = runner.invoke(cli, ["--json", "project", "build", "list"])
    result = runner.invoke(
        cli,
        ["--json", "project", "build", "list", "--project-id", "494", "--search", "1.1"],
    )

    assert invalid.exit_code == 2
    assert result.exit_code == 0
    assert json.loads(result.output)["data"] == [
        {
            "id": "296",
            "name": "v1.1.1",
            "project_id": 494,
            "product_id": None,
        }
    ]


def test_resolve_rejects_missing_fields_and_conflicting_modes() -> None:
    runner = CliRunner()
    common = ["--json", "qa", "bug", "resolve", "70455"]

    missing = runner.invoke(cli, common)
    multiple = runner.invoke(cli, [*common, "--inspect", "--plan"])

    assert json.loads(missing.output)["error"]["code"] == "USAGE_ERROR"
    assert json.loads(multiple.output)["error"]["code"] == "USAGE_ERROR"


def test_structured_application_failure_always_has_nonzero_exit_code(monkeypatch) -> None:
    class Application:
        backend_name = "legacy"

        async def resolve(self, intent):
            del intent
            raise CommandError(
                "BUILD_NOT_ALLOWED",
                "指定解决版本不在允许列表中",
                details={"build": "missing"},
            )

    class Runtime:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self):
            application = Application()
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name=application.backend_name,
                raw=SimpleNamespace(get=getattr(application, "raw_get", None)),
                catalog=SimpleNamespace(builds=getattr(application, "builds", None)),
                bugs=SimpleNamespace(
                    resolve=getattr(application, "resolve", None),
                    plan_resolution=getattr(application, "resolve", None),
                    iter=getattr(application, "iter_bugs", None),
                ),
                bug_ops=SimpleNamespace(
                    assignment=SimpleNamespace(plan=getattr(application, "plan_assignment", None)),
                    resolution=SimpleNamespace(
                        inspect=getattr(application, "resolve", None),
                        plan=getattr(application, "resolve", None),
                    ),
                    comment=SimpleNamespace(
                        inspect=getattr(application, "comment_inspect", None),
                        plan_document=getattr(application, "comment_plan", None),
                    ),
                ),
            )

        async def __aexit__(self, *args) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)

    result = CliRunner().invoke(
        cli,
        [
            "--base-url",
            "http://zentao.test/zentao",
            "--account",
            "tester",
            "--json",
            "qa",
            "bug",
            "resolve",
            "70455",
            "--plan",
            "--resolution",
            "fixed",
            "--build",
            "missing",
        ],
    )

    assert result.exit_code != 0
    payload = json.loads(result.output)
    assert payload["ok"] is False
    assert payload["error"]["code"] == "BUILD_NOT_ALLOWED"


def test_human_error_output_uses_the_central_redaction_policy() -> None:
    @click.command()
    def command() -> None:
        emit_result(
            CommandResult.failure(
                "test",
                CommandError("API_ERROR", "password=plain Token token-value"),
            ),
            json_mode=False,
        )

    result = CliRunner().invoke(command)

    assert result.exit_code == 0
    assert "plain" not in result.output
    assert "token-value" not in result.output
    assert result.output.count("<redacted>") == 2


def test_json_output_is_utf8_even_when_text_stdout_encoding_is_not(monkeypatch) -> None:
    binary = io.BytesIO()
    stdout = io.TextIOWrapper(binary, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", stdout)

    emit_result(
        CommandResult.success(
            "qa.bug.resolve",
            {"plan": {"payload": {"comment": "中文修复备注"}}},
        ),
        json_mode=True,
    )
    stdout.flush()

    payload = json.loads(binary.getvalue().decode("utf-8"))
    assert payload["data"]["plan"]["payload"]["comment"] == "中文修复备注"


def test_jsonl_file_contains_item_and_summary_and_stdout_response(tmp_path, monkeypatch) -> None:
    class Application:
        backend_name = "legacy"

        async def iter_bugs(self, query):
            del query
            yield BugSummary(id=7, title="结果错误", status="active")

    class Runtime:
        def __init__(self, *args, **kwargs) -> None:
            del args, kwargs

        async def __aenter__(self):
            application = Application()
            from types import SimpleNamespace

            return SimpleNamespace(
                backend_name=application.backend_name,
                raw=SimpleNamespace(get=getattr(application, "raw_get", None)),
                catalog=SimpleNamespace(builds=getattr(application, "builds", None)),
                bugs=SimpleNamespace(
                    resolve=getattr(application, "resolve", None),
                    plan_resolution=getattr(application, "resolve", None),
                    iter=getattr(application, "iter_bugs", None),
                ),
                bug_ops=SimpleNamespace(
                    assignment=SimpleNamespace(plan=getattr(application, "plan_assignment", None)),
                    resolution=SimpleNamespace(
                        inspect=getattr(application, "resolve", None),
                        plan=getattr(application, "resolve", None),
                    ),
                    comment=SimpleNamespace(
                        inspect=getattr(application, "comment_inspect", None),
                        plan_document=getattr(application, "comment_plan", None),
                    ),
                ),
            )

        async def __aexit__(self, *args) -> None:
            del args

    monkeypatch.setattr("zentao_cli.presentation.execution.ApplicationRuntime", Runtime)
    output = tmp_path / "qa.bug.jsonl"

    result = CliRunner().invoke(
        cli,
        [
            "--base-url",
            "http://zentao.test/zentao",
            "--account",
            "tester",
            "qa",
            "bug",
            "list",
            "--scope",
            "assigned",
            "--format",
            "jsonl",
            "--output",
            str(output),
        ],
    )

    assert result.exit_code == 0, result.output
    records = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert [record["type"] for record in records] == ["item", "summary"]
    assert all(record["schema"] == "zentao-cli.stream/v2" for record in records)
    assert "raw" not in records[0]["data"]
    response = json.loads(result.output)
    assert response["schema"] == "zentao-cli.response/v2"
    assert response["data"]["returned"] == 1


def test_nested_discovery_does_not_read_profiles_or_credentials(monkeypatch) -> None:
    import importlib

    module = importlib.import_module("zentao_cli.presentation.cli")

    def forbidden(*args, **kwargs):
        raise AssertionError("discovery attempted to load configuration")

    monkeypatch.setattr(module, "profile_service", forbidden)
    runner = CliRunner()
    for command in (
        ["qa", "bug"],
        ["project", "build"],
        ["product", "product"],
        ["system", "profile"],
        ["system", "auth"],
        ["system", "server"],
        ["org", "user"],
        ["debug", "raw"],
        ["ops"],
    ):
        result = runner.invoke(cli, ["--profile", "absent", *command, "--help"])
        assert result.exit_code == 0, result.output


def test_three_level_error_path_excludes_option_values_and_target_id() -> None:
    result = CliRunner().invoke(
        cli, ["--json", "--profile=default", "qa", "bug", "show", "7", "--view", "bad"]
    )
    assert result.exit_code == 2
    assert json.loads(result.output)["command"] == "qa.bug.show"


def test_human_renderer_recognizes_canonical_bug_command() -> None:
    @click.command()
    def command() -> None:
        emit_result(CommandResult.success("qa.bug.list", {"bugs": []}), json_mode=False)

    result = CliRunner().invoke(command)
    assert result.exit_code == 0
    assert "Returned: 0" in result.output


def test_removed_flat_commands_fail_without_legacy_aliases() -> None:
    for old in (
        "bugs",
        "projects",
        "products",
        "builds",
        "config",
        "auth",
        "server",
        "doctor",
        "user",
        "raw",
        "files",
        "capabilities",
        "operations",
        "repl",
    ):
        result = CliRunner().invoke(cli, ["--json", old])
        assert result.exit_code == 2, result.output
        assert json.loads(result.output)["error"]["code"] == "USAGE_ERROR"


def test_registered_resource_renderers_show_exact_hours_and_redact_external_secrets() -> None:
    @click.command()
    def command() -> None:
        emit_result(
            CommandResult.success(
                "work.daily.show",
                {
                    "work_date": "2026-09-04",
                    "account": "tester",
                    "hours": "0.30",
                    "items": [
                        {
                            "id": 1,
                            "task_id": 123,
                            "hours": "0.30",
                            "remaining": "2",
                            "work_date": "2026-09-04",
                            "account": "tester",
                            "work": "password=hidden-value",
                        }
                    ],
                    "task_ids": [123],
                    "project_ids": [],
                    "complete": True,
                    "failures": [],
                    "coverage": "explicit-scope",
                },
            ),
            json_mode=False,
        )

    result = CliRunner().invoke(command)
    assert result.exit_code == 0
    assert "Hours: 0.30" in result.output
    assert "explicit-scope" in result.output
    assert "hidden-value" not in result.output


def test_profile_service_runs_over_the_injected_repository_port() -> None:
    calls: list[str] = []

    class Repository:
        def config_path(self) -> Path:
            calls.append("config_path")
            return Path("fake-config.toml")

        def load_profile(self, name: str | None = None) -> Profile:
            calls.append(f"load:{name}")
            return Profile(
                name=name or "saved",
                base_url="http://saved.test/zentao",
                account="saved",
                backend="legacy",
                timeout=30,
            )

        def list_profiles(self) -> list[str]:
            calls.append("list")
            return ["saved"]

        def save_profile(self, profile: Profile, *, make_default: bool = False) -> Path:
            calls.append(f"save:{profile.name}:{make_default}")
            return Path("fake-config.toml")

        def resolve_credential(self, profile: Profile, *, required: bool = True):
            calls.append(f"credential:{profile.name}:{required}")
            return ResolvedCredential(None, CredentialSource.MISSING)

    service = ProfileService(Repository())
    effective = service.effective(
        name=None,
        base_url="http://override.test/zentao",
        account=None,
        backend="rest-v1",
        timeout=None,
        verify_tls=False,
    )
    listed = service.list()
    path = service.path()
    shown = service.show(effective)
    saved = service.save(effective, make_default=True)

    assert effective.name == "saved"
    assert effective.base_url == "http://override.test/zentao"
    assert effective.account == "saved"
    assert effective.backend == "rest-v1"
    assert effective.verify_tls is False
    assert listed == ["saved"]
    assert path == "fake-config.toml"
    assert shown["config_path"] == "fake-config.toml"
    assert shown["credential_source"] == "missing"
    assert shown["credential_available"] is False
    assert saved == {"saved": "fake-config.toml", "profile": "saved"}
    assert calls == [
        "load:None",
        "list",
        "config_path",
        "credential:saved:False",
        "config_path",
        "save:saved:True",
    ]


async def test_access_service_wires_credential_probe_and_runtime_ports() -> None:
    events: list[str] = []

    class Credentials:
        def store(self, profile: Profile, password: str) -> None:
            del password
            events.append(f"store:{profile.name}")

        def clear(self, profile: Profile) -> dict[str, bool]:
            events.append(f"clear:{profile.name}")
            return {"credential_removed": True, "session_removed": False}

    async def fake_probe(profile: Profile, *, transport=None) -> ProbeResult:
        del transport
        events.append(f"probe:{profile.name}")
        return ProbeResult(
            base_url=profile.base_url,
            backend=BackendState.LEGACY,
            reachable=True,
            version="12.4.2",
        )

    class Runtime:
        backend_name = "legacy"
        capabilities = BackendCapabilities(identity=True)
        authentication = AuthenticationState(
            method=AuthenticationMethod.PASSWORD_LOGIN,
            session_reused=False,
            session_age_seconds=0,
        )

        def __init__(
            self,
            profile: Profile,
            *,
            concurrency: int = 1,
            transport=None,
            credential=None,
            session_vault=None,
        ) -> None:
            del transport, credential, session_vault
            events.append(f"runtime:{profile.name}:{concurrency}")

        async def __aenter__(self) -> Runtime:
            return self

        async def __aexit__(self, *args: object) -> None:
            del args

        async def identity(self) -> IdentitySummary:
            return IdentitySummary(id=7, account="tester", display_name="Test")

        async def server_info(self) -> ProbeResult:
            return ProbeResult(
                base_url="http://zentao.test/zentao",
                backend=BackendState.LEGACY,
                reachable=True,
                version="12.4.2",
            )

    class Credential:
        secret = "dummy"
        source = CredentialSource.ENVIRONMENT
        available = True

    def resolve(profile: Profile, *, required: bool = True) -> Credential:
        events.append(f"resolve:{profile.name}:{required}")
        return Credential()

    service = AccessService(
        credentials=Credentials(),
        probe=fake_probe,
        runtime_factory=Runtime,
        resolve_credential=resolve,
    )
    profile = Profile(
        name="demo",
        base_url="http://zentao.test/zentao",
        account="tester",
        backend="legacy",
    )

    probed = await service.probe(profile)
    report = await service.diagnose(profile, concurrency=3)
    stored = service.store_credential(profile, "dummy-password")
    cleared = service.clear_credentials(profile)
    checked = authentication_report(Runtime(profile), account="tester")

    assert probed.reachable is True
    assert probed.capabilities.identity is True
    assert report.authenticated is True
    assert report.backend == "legacy"
    assert report.identity is not None and report.identity.account == "tester"
    assert report.authentication is not None
    assert report.authentication.method == "password-login"
    assert report.credentials.available is True
    assert stored.stored is True
    assert cleared == {"credential_removed": True, "session_removed": False}
    assert checked.authenticated is True
    assert checked.backend == "legacy"
    assert checked.account == "tester"
    assert events == [
        "probe:demo",
        "resolve:demo:False",
        "runtime:demo:3",
        "store:demo",
        "clear:demo",
        "runtime:demo:1",
    ]
