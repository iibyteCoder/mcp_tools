from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from collections.abc import Generator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from zentao_cli.adapters.authentication import KeyringSessionVault, StoredSession
from zentao_cli.adapters.config import CredentialSource, ResolvedCredential
from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.composition import access_service
from zentao_cli.domain import Profile, SessionExpiredError
from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.bugs.models import BugQuery
from zentao_cli.modules.catalog.adapters import CatalogGateway


class MemorySessionVault:
    def __init__(self, session: StoredSession | None = None) -> None:
        self.session = session
        self.delete_count = 0

    @contextmanager
    def locked(self, profile: Profile, backend: str) -> Generator[None, None, None]:
        del profile, backend
        yield

    def load(self, profile: Profile, backend: str) -> StoredSession | None:
        del profile, backend
        return self.session

    def store(self, profile: Profile, session: StoredSession) -> None:
        del profile
        self.session = session

    def delete(self, profile: Profile, backend: str) -> bool:
        del profile, backend
        existed = self.session is not None
        self.session = None
        self.delete_count += int(existed)
        return existed


def _resolve_cli() -> list[str]:
    installed = shutil.which("zentao-cli")
    return [installed] if installed else [sys.executable, "-m", "zentao_cli"]


def _cli_environment(tmp_path: Path) -> dict[str, str]:
    tests_path = str(Path(__file__).parent)
    existing_pythonpath = os.environ.get("PYTHONPATH")
    return {
        **os.environ,
        "PYTHON_KEYRING_BACKEND": "support_keyring.FileKeyring",
        "PYTHONPATH": (
            f"{tests_path}{os.pathsep}{existing_pythonpath}" if existing_pythonpath else tests_path
        ),
        "ZENTAO_CONFIG_DIR": str(tmp_path / "config"),
        "ZENTAO_PASSWORD": "test-only",
        "ZENTAO_TEST_KEYRING_FILE": str(tmp_path / "keyring.json"),
    }


def _auth_prefix(base_url: str) -> list[str]:
    return [
        *_resolve_cli(),
        "--base-url",
        base_url,
        "--account",
        "tester",
        "--backend",
        "legacy",
        "--json",
    ]


@contextmanager
def _session_server() -> Generator[Any, None, None]:
    class Handler(BaseHTTPRequestHandler):
        login_posts = 0
        valid_sessions: set[str] = set()

        def do_GET(self) -> None:  # noqa: N802
            parsed = urlsplit(self.path)
            if parsed.path.endswith("api-getsessionid.json"):
                self._envelope({"sessionID": "cached-session", "sessionName": "zentaosid"})
                return
            if parsed.path.endswith("my-profile.json"):
                session_id = parse_qs(parsed.query).get("zentaosid", [""])[0]
                if session_id not in type(self).valid_sessions:
                    self._write(json.dumps({"status": "fail", "reason": "login required"}).encode())
                    return
                self._envelope({"user": {"id": "7", "account": "tester", "realname": "Test User"}})
                return
            self._write(b"<script src='all.js?v=12.4.2'></script>", "text/html")

        def do_POST(self) -> None:  # noqa: N802
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length:
                self.rfile.read(content_length)
            type(self).login_posts += 1
            type(self).valid_sessions.add("cached-session")
            self._write(json.dumps({"status": "success"}).encode())

        def _envelope(self, value: dict[str, Any]) -> None:
            self._write(json.dumps({"status": "success", "data": json.dumps(value)}).encode())

        def _write(self, body: bytes, content_type: str = "application/json") -> None:
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            del format, args

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/zentao", Handler
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_two_cli_processes_reuse_one_authenticated_session(tmp_path: Path) -> None:
    with _session_server() as (base_url, handler):
        env = _cli_environment(tmp_path)
        command = [*_auth_prefix(base_url), "system", "auth", "check"]

        results = [
            subprocess.run(command, capture_output=True, text=True, env=env, timeout=30)
            for _ in range(2)
        ]

    assert [result.returncode for result in results] == [0, 0]
    assert handler.login_posts == 1
    assert json.loads(results[0].stdout)["data"]["authentication"] == {
        "method": "password-login",
        "session_reused": False,
        "session_age_seconds": 0,
    }
    assert json.loads(results[1].stdout)["data"]["authentication"]["method"] == ("cached-session")


def test_session_lock_filename_contains_only_an_opaque_fingerprint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ZENTAO_CONFIG_DIR", str(tmp_path / "config"))
    profile = Profile(base_url="http://127.0.0.1/zentao", account="tester", backend="legacy")

    with KeyringSessionVault().locked(profile, "legacy"):
        lock_names = [path.name for path in (tmp_path / "config" / "locks").iterdir()]

    assert len(lock_names) == 1
    assert "tester" not in lock_names[0] and "127.0.0.1" not in lock_names[0]


def test_stored_session_repr_never_contains_session_material() -> None:
    now = datetime.now(UTC)
    session = StoredSession(
        backend="legacy",
        account="tester",
        session_name="secret-cookie-name",
        session_id="secret-session-id",
        created_at=now,
        expires_at=now + timedelta(hours=8),
    )

    representation = repr(session)

    assert "secret-cookie-name" not in representation
    assert "secret-session-id" not in representation


def test_auth_clear_invalidates_cached_session(tmp_path: Path) -> None:
    with _session_server() as (base_url, handler):
        env = _cli_environment(tmp_path)
        prefix = _auth_prefix(base_url)

        first = subprocess.run(
            [*prefix, "system", "auth", "check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        cleared = subprocess.run(
            [*prefix, "system", "auth", "clear"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        after_clear = subprocess.run(
            [*prefix, "system", "auth", "check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    assert [first.returncode, cleared.returncode, after_clear.returncode] == [0, 0, 0]
    assert handler.login_posts == 2
    assert json.loads(cleared.stdout)["data"] == {
        "credential_removed": False,
        "session_removed": True,
    }


def test_auth_store_invalidates_cached_session(tmp_path: Path) -> None:
    with _session_server() as (base_url, handler):
        env = _cli_environment(tmp_path)
        prefix = _auth_prefix(base_url)

        first = subprocess.run(
            [*prefix, "system", "auth", "check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        stored = subprocess.run(
            [*prefix, "system", "auth", "store", "--password-stdin"],
            input="replacement-password\n",
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        after_store = subprocess.run(
            [*prefix, "system", "auth", "check"],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )

    assert [first.returncode, stored.returncode, after_store.returncode] == [0, 0, 0]
    assert json.loads(stored.stdout)["data"]["stored"] is True
    assert handler.login_posts == 2
    assert json.loads(after_store.stdout)["data"]["authentication"]["method"] == "password-login"


@pytest.mark.skipif(os.name != "nt", reason="Windows ConPTY regression")
def test_auth_store_password_stdin_does_not_echo_in_pty(tmp_path: Path) -> None:
    from winpty import PtyProcess

    password = "pty-secret-must-never-echo"
    process = PtyProcess.spawn(
        [
            *_auth_prefix("http://127.0.0.1/zentao"),
            "system",
            "auth",
            "store",
            "--password-stdin",
        ],
        cwd=str(Path(__file__).parents[1]),
        env=_cli_environment(tmp_path),
    )
    process.write(f"{password}\r\n")
    transcript_parts: list[str] = []
    while process.isalive():
        try:
            transcript_parts.append(process.read(4096))
        except EOFError:
            break
    with suppress(EOFError):
        transcript_parts.append(process.read(4096))
    exit_code = process.wait()
    transcript = "".join(transcript_parts)

    assert exit_code == 0, transcript
    assert password not in transcript
    assert '"stored": true' in transcript


async def test_doctor_reuses_valid_session_without_available_password() -> None:
    now = datetime.now(UTC)
    vault = MemorySessionVault(
        StoredSession(
            backend="legacy",
            account="tester",
            session_name="zentaosid",
            session_id="cached-session",
            created_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
        )
    )
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("my-profile.json"):
            assert request.url.params["zentaosid"] == "cached-session"
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        return httpx.Response(200, text='<script src="all.js?v=12.4.2"></script>')

    report = await access_service().diagnose(
        Profile(
            name="test",
            base_url="http://zentao.test/zentao",
            account="tester",
            backend="legacy",
        ),
        credential=ResolvedCredential(None, CredentialSource.MISSING),
        transport=httpx.MockTransport(handler),
        session_vault=vault,
    )

    assert report.authenticated is True
    assert report.authentication.method == "cached-session"
    assert report.authentication.session_reused is True
    assert "GET /zentao/my-profile.json" in requests
    assert not any("getsessionid" in request or request.startswith("POST") for request in requests)


@pytest.mark.parametrize(
    "stale_profile_data",
    ['{"locate":"/zentao/user-login.html"}', "{}"],
)
async def test_doctor_rejects_invalid_cached_identity(stale_profile_data: str) -> None:
    now = datetime.now(UTC)
    vault = MemorySessionVault(
        StoredSession(
            backend="legacy",
            account="tester",
            session_name="zentaosid",
            session_id="stale-session",
            created_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
        )
    )
    login_posts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_posts
        session_id = request.url.params.get("zentaosid")
        if request.url.path.endswith("my-profile.json"):
            if session_id == "stale-session":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html; Language=UTF-8; charset=UTF-8"},
                    json={
                        "status": "success",
                        "data": stale_profile_data,
                        "md5": "irrelevant",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"fresh-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            login_posts += 1
            return httpx.Response(200, json={"status": "success"})
        return httpx.Response(200, text='<script src="all.js?v=12.4.2"></script>')

    report = await access_service().diagnose(
        Profile(
            name="test",
            base_url="http://zentao.test/zentao",
            account="tester",
            backend="legacy",
        ),
        credential=ResolvedCredential("secret", CredentialSource.ENVIRONMENT),
        transport=httpx.MockTransport(handler),
        session_vault=vault,
    )

    assert report.authenticated is True
    assert report.authentication.method == "password-login"
    assert report.authentication.session_reused is False
    assert login_posts == 1
    assert vault.delete_count == 1
    assert vault.session is not None and vault.session.session_id == "fresh-session"


def test_parallel_cli_processes_collapse_to_one_login(tmp_path: Path) -> None:
    with _session_server() as (base_url, handler):
        env = _cli_environment(tmp_path)
        command = [*_auth_prefix(base_url), "system", "auth", "check"]
        processes = [
            subprocess.Popen(
                command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env
            )
            for _ in range(4)
        ]
        results = [process.communicate(timeout=40) for process in processes]

    assert [process.returncode for process in processes] == [0, 0, 0, 0], results
    assert handler.login_posts == 1
    methods = [json.loads(stdout)["data"]["authentication"]["method"] for stdout, _ in results]
    assert methods.count("password-login") == 1
    assert methods.count("cached-session") == 3


@pytest.mark.parametrize("failure", ["expired", "rejected", "wrong-account"])
async def test_invalid_cached_session_refreshes_with_exactly_one_login(failure: str) -> None:
    now = datetime.now(UTC)
    vault = MemorySessionVault(
        StoredSession(
            backend="legacy",
            account="other" if failure == "wrong-account" else "tester",
            session_name="zentaosid",
            session_id="stale-session",
            created_at=now - timedelta(minutes=5),
            expires_at=now - timedelta(seconds=1)
            if failure == "expired"
            else now + timedelta(hours=1),
        )
    )
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(f"{request.method} {request.url.path}?{request.url.query.decode()}")
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"fresh-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            return httpx.Response(200, json={"status": "success"})
        if request.url.path.endswith("my-profile.json"):
            if request.url.params.get("zentaosid") == "stale-session":
                return httpx.Response(200, json={"status": "fail", "reason": "login required"})
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        raise AssertionError(f"unexpected request: {request.url}")

    client = ZentaoGateway(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        session_vault=vault,
    )
    async with client:
        state = client.authentication

    assert state.method == "password-login"
    assert state.session_reused is False
    assert sum(request.startswith("POST") for request in requests) == 1
    assert vault.delete_count == 1
    assert vault.session is not None and vault.session.session_id == "fresh-session"
    assert (
        timedelta(hours=7, minutes=59)
        < (vault.session.expires_at - vault.session.created_at)
        <= timedelta(hours=8)
    )


async def test_expired_session_during_read_refreshes_and_retries_once() -> None:
    now = datetime.now(UTC)
    vault = MemorySessionVault(
        StoredSession(
            backend="legacy",
            account="tester",
            session_name="zentaosid",
            session_id="stale-session",
            created_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
        )
    )
    profile_checks = 0
    project_requests = 0
    login_posts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal profile_checks, project_requests, login_posts
        session_id = request.url.params.get("zentaosid")
        if request.url.path.endswith("my-profile.json"):
            profile_checks += 1
            if session_id == "stale-session" and profile_checks > 1:
                return httpx.Response(200, json={"status": "fail", "reason": "login required"})
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        if request.url.path.endswith("project-all.json"):
            project_requests += 1
            if session_id == "stale-session":
                return httpx.Response(200, json={"status": "fail", "reason": "login required"})
            return httpx.Response(
                200,
                json={"status": "success", "data": '{"projects":{"12":"Teaching"}}'},
            )
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"fresh-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            login_posts += 1
            return httpx.Response(200, json={"status": "success"})
        raise AssertionError(f"unexpected request: {request.url}")

    client = ZentaoGateway(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        session_vault=vault,
    )
    async with client:
        projects = await CatalogGateway(client).projects()

    assert [(project.id, project.name) for project in projects] == [(12, "Teaching")]
    assert project_requests == 2
    assert login_posts == 1
    assert vault.session is not None and vault.session.session_id == "fresh-session"


async def test_login_locator_during_bug_list_refreshes_and_does_not_return_empty() -> None:
    now = datetime.now(UTC)
    vault = MemorySessionVault(
        StoredSession(
            backend="legacy",
            account="tester",
            session_name="zentaosid",
            session_id="stale-session",
            created_at=now - timedelta(minutes=5),
            expires_at=now + timedelta(hours=1),
        )
    )
    bug_requests = 0
    login_posts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal bug_requests, login_posts
        session_id = request.url.params.get("zentaosid")
        if request.url.path.endswith("my-profile.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        if "my-bug-assignedTo" in request.url.path:
            bug_requests += 1
            if session_id == "stale-session":
                return httpx.Response(
                    200,
                    headers={"content-type": "text/html; Language=UTF-8; charset=UTF-8"},
                    json={
                        "status": "success",
                        "data": '{"locate":"/zentao/user-login.html"}',
                        "md5": "irrelevant",
                    },
                )
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": (
                        '{"bugs":[{"id":"71482","title":"Queue item",'
                        '"status":"active"}],"pager":{"recTotal":"1"}}'
                    ),
                },
            )
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"fresh-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            login_posts += 1
            return httpx.Response(200, json={"status": "success"})
        raise AssertionError(f"unexpected request: {request.url}")

    client = ZentaoGateway(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        session_vault=vault,
    )
    async with client:
        bugs = await BugGateway(client).bugs(BugQuery(limit=500))

    assert [(bug.id, bug.title) for bug in bugs] == [(71482, "Queue item")]
    assert bug_requests == 2
    assert login_posts == 1


async def test_repeated_login_locator_during_read_returns_session_expired() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"active-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            return httpx.Response(200, json={"status": "success"})
        if request.url.path.endswith("my-profile.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        if "my-bug-assignedTo" in request.url.path:
            return httpx.Response(
                200,
                headers={"content-type": "text/html; Language=UTF-8; charset=UTF-8"},
                json={
                    "status": "success",
                    "data": '{"locate":"/zentao/user-login.html"}',
                    "md5": "irrelevant",
                },
            )
        raise AssertionError(f"unexpected request: {request.url}")

    client = ZentaoGateway(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        session_vault=MemorySessionVault(),
    )
    with pytest.raises(SessionExpiredError):
        async with client:
            await BugGateway(client).bugs(BugQuery(limit=500))

    assert requests.count("POST /zentao/user-login.json") == 2
    assert sum("my-bug-assignedTo" in request for request in requests) == 2


async def test_expired_session_during_write_is_not_replayed() -> None:
    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("api-getsessionid.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"sessionID":"active-session","sessionName":"zentaosid"}',
                },
            )
        if request.url.path.endswith("user-login.json"):
            return httpx.Response(200, json={"status": "success"})
        if request.url.path.endswith("my-profile.json"):
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "data": '{"user":{"id":"7","account":"tester","realname":"Test User"}}',
                },
            )
        if request.url.path.endswith("bug-resolve-7.json"):
            return httpx.Response(200, json={"status": "fail", "reason": "login required"})
        raise AssertionError(f"unexpected request: {request.url}")

    client = ZentaoGateway(
        Profile(base_url="http://zentao.test/zentao", account="tester", backend="legacy"),
        "secret",
        transport=httpx.MockTransport(handler),
        session_vault=MemorySessionVault(),
    )
    with pytest.raises(SessionExpiredError):
        async with client:
            await BugGateway(client).resolve_bug(
                7, {"resolution": "fixed", "resolvedBuild": "trunk"}
            )

    assert requests.count("POST /zentao/bug-resolve-7.json") == 1
    assert requests.count("POST /zentao/user-login.json") == 1
