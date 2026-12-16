"""Unauthenticated server capability probe."""

from __future__ import annotations

import re

import httpx

from zentao_cli.adapters.http import decode_legacy_envelope, raise_http
from zentao_cli.adapters.http_client import create_client
from zentao_cli.domain import ApiError, BackendState, ConfigurationError, ProbeResult, Profile


def parse_login_page(
    profile: Profile, response: httpx.Response, *, backend: BackendState = BackendState.UNKNOWN
) -> ProbeResult:
    raise_http(response)
    version_match = re.search(r"(?:all\.js|default\.css)\?v=([0-9.]+)", response.text)
    return ProbeResult(
        base_url=profile.base_url,
        backend=backend,
        reachable=True,
        version=version_match.group(1) if version_match else None,
    )


async def probe(
    profile: Profile, *, transport: httpx.AsyncBaseTransport | None = None
) -> ProbeResult:
    if not profile.base_url:
        raise ConfigurationError("尚未配置禅道地址")
    try:
        async with create_client(
            base_url=f"{profile.base_url.rstrip('/')}/",
            timeout=profile.timeout,
            verify=profile.verify_tls,
            transport=transport,
        ) as http:
            response = await http.get("user-login.html")
            page = parse_login_page(profile, response)
            legacy = await http.get("api-getsessionid.json")
            if legacy.status_code == 200:
                try:
                    decode_legacy_envelope(legacy)
                except ApiError:
                    pass
                else:
                    return ProbeResult(
                        base_url=profile.base_url,
                        backend=BackendState.LEGACY,
                        reachable=True,
                        version=page.version,
                    )
            return ProbeResult(
                base_url=profile.base_url,
                backend=BackendState.UNKNOWN,
                reachable=True,
                version=page.version,
                detail="登录页可达，但没有发现受支持的免认证 API",
            )
    except httpx.HTTPError as error:
        return ProbeResult(
            base_url=profile.base_url,
            backend=BackendState.UNKNOWN,
            reachable=False,
            detail=str(error),
        )


__all__ = ["parse_login_page", "probe"]
