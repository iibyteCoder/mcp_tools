from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from typing import TypeVar

import httpx

from zentao_cli.adapters.authentication import AuthenticationCoordinator, SessionVault
from zentao_cli.adapters.http import JSON_MEDIA_TYPE
from zentao_cli.adapters.http_client import create_client
from zentao_cli.adapters.legacy import LegacySessionBackend
from zentao_cli.adapters.ports import BackendPort
from zentao_cli.adapters.probe import parse_login_page
from zentao_cli.adapters.rest import RestV1Backend
from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    AuthenticationState,
    BackendCapabilities,
    BackendName,
    BackendState,
    ConfigurationError,
    IdentitySummary,
    ProbeResult,
    Profile,
    SessionExpiredError,
)
from zentao_cli.domain.limits import DEFAULT_CONCURRENCY
from zentao_cli.version import __version__

ReadResult = TypeVar("ReadResult")


class ZentaoGateway:
    def __init__(
        self,
        profile: Profile,
        password: str | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        concurrency: int = DEFAULT_CONCURRENCY,
        session_vault: SessionVault | None = None,
    ) -> None:
        if not profile.base_url:
            raise ConfigurationError("尚未配置禅道地址")
        if not profile.account:
            raise ConfigurationError("尚未配置禅道账号")
        if concurrency < 1:
            raise ConfigurationError("并发数必须大于零")
        self.profile_config = profile
        self._password = password
        self._authentication_coordinator = AuthenticationCoordinator(session_vault)
        self._authentication: AuthenticationState | None = None
        self._identity: IdentitySummary | None = None
        self.concurrency = concurrency
        self._network_semaphore = asyncio.Semaphore(concurrency)
        self.http = create_client(
            base_url=f"{profile.base_url.rstrip('/')}/",
            timeout=profile.timeout,
            verify=profile.verify_tls,
            headers={"Accept": JSON_MEDIA_TYPE, "User-Agent": f"zentao-cli/{__version__}"},
            transport=transport,
            limits=httpx.Limits(
                max_connections=concurrency,
                max_keepalive_connections=concurrency,
            ),
        )
        self.backend: BackendPort | None = None

    async def __aenter__(self) -> ZentaoGateway:
        await self.connect()
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    @property
    def backend_name(self) -> BackendState:
        return self.backend.name if self.backend else BackendState.DISCONNECTED

    @property
    def capabilities(self) -> BackendCapabilities:
        return self.require_backend().capabilities

    @property
    def authentication(self) -> AuthenticationState:
        if self._authentication is None:
            raise ApiError("客户端尚未完成认证")
        return self._authentication

    async def connect(self) -> None:
        candidates: Sequence[type[LegacySessionBackend] | type[RestV1Backend]]
        match self.profile_config.backend:
            case BackendName.LEGACY:
                candidates = (LegacySessionBackend,)
            case BackendName.REST_V1:
                candidates = (RestV1Backend,)
            case _:
                candidates = (LegacySessionBackend, RestV1Backend)
        outcome = await self._authentication_coordinator.connect(
            self.profile_config,
            self._password,
            self.http,
            candidates,
        )
        self.backend = outcome.backend
        self._identity = outcome.identity
        self._authentication = outcome.state

    async def close(self) -> None:
        self._password = ""
        await self.http.aclose()

    def require_backend(self) -> BackendPort:
        if self.backend is None:
            raise ApiError("客户端尚未连接")
        return self.backend

    async def _refresh_legacy_session(self) -> None:
        try:
            outcome = await self._authentication_coordinator.connect(
                self.profile_config,
                self._password,
                self.http,
                (LegacySessionBackend,),
                force_legacy_refresh=True,
            )
        except (AuthenticationError, ConfigurationError) as error:
            raise SessionExpiredError(
                "禅道身份已过期且自动重新认证失败，请重新执行 auth store"
            ) from error
        self.backend = outcome.backend
        self._identity = outcome.identity
        self._authentication = outcome.state

    async def read(self, operation: Callable[[BackendPort], Awaitable[ReadResult]]) -> ReadResult:
        backend = self.require_backend()
        try:
            async with self._network_semaphore:
                return await operation(backend)
        except SessionExpiredError:
            if not isinstance(backend, LegacySessionBackend):
                raise
        await self._refresh_legacy_session()
        async with self._network_semaphore:
            return await operation(self.require_backend())

    async def me(self) -> IdentitySummary:
        if self._identity is None:
            raise ApiError("客户端尚未完成身份验证")
        return self._identity

    async def server_info(self) -> ProbeResult:
        response = await self.http.get("user-login.html")
        return parse_login_page(self.profile_config, response, backend=self.backend_name)

    async def write(self, operation: Callable[[BackendPort], Awaitable[ReadResult]]) -> ReadResult:
        """Serialize within the connection budget without replaying uncertain writes."""
        async with self._network_semaphore:
            return await operation(self.require_backend())
