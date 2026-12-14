"""Shared test setup.

The suite builds several raw ``httpx`` clients with ``MockTransport``. httpx
still parses ``no_proxy`` from the ambient environment for those, so a host that
exports a bracketed IPv6 bypass entry (``[::1]``) would fail unrelated tests at
client construction. Production code normalises the same value in
``zentao_cli.adapters.http_client``; doing it once here keeps the suite
independent of the host shell without changing what is under test.
"""

from __future__ import annotations

import pytest

from zentao_cli.adapters.http_client import normalize_bypass_environment


@pytest.fixture(scope="session", autouse=True)
def _normalized_proxy_environment() -> None:
    normalize_bypass_environment()
