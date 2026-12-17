"""The only production composition entry point.

This module wires concrete adapters into the application services and owns the
connection lifecycle. Use-case logic lives in ``zentao_cli.application``; the
presentation layer only reaches the adapters through the wired services exposed
here.
"""

from __future__ import annotations

from pathlib import Path
from types import TracebackType
from typing import cast

import httpx
from platformdirs import user_data_dir

from zentao_cli.adapters.authentication import (
    SessionVault,
    build_session_vault,
    clear_authentication,
    store_authentication,
)
from zentao_cli.adapters.config import (
    ResolvedCredential,
    config_path,
    list_profiles,
    load_profile,
    resolve_credential,
    save_profile,
)
from zentao_cli.adapters.gateway import ZentaoGateway
from zentao_cli.adapters.probe import probe
from zentao_cli.application.access import AccessService
from zentao_cli.application.facade import ZentaoApplication
from zentao_cli.application.ports import CredentialPort, SessionVaultPort
from zentao_cli.application.profiles import ProfileService
from zentao_cli.application.services import FileService, RawService
from zentao_cli.bootstrap.bugs import create_bug_services
from zentao_cli.bootstrap.work import create_work_services
from zentao_cli.domain import Profile
from zentao_cli.domain.limits import DEFAULT_CONCURRENCY
from zentao_cli.modules.bugs.adapters import BugGateway
from zentao_cli.modules.catalog.adapters import CatalogGateway
from zentao_cli.modules.catalog.service import CatalogService
from zentao_cli.platform.digests import content_digest
from zentao_cli.platform.operations import OperationRegistry, OperationService
from zentao_cli.platform.operations.store import OperationStore


class ApplicationRuntime:
    """Build the application graph and own the connection lifecycle."""

    def __init__(
        self,
        profile: Profile,
        *,
        concurrency: int = DEFAULT_CONCURRENCY,
        transport: httpx.AsyncBaseTransport | None = None,
        credential: CredentialPort | None = None,
        session_vault: SessionVaultPort | None = None,
    ) -> None:
        resolved = credential or resolve_credential(profile, required=False)
        # SessionVaultPort is an opaque marker; the adapter owns the concrete methods.
        vault = cast(SessionVault, session_vault) if session_vault else build_session_vault()
        self._client = ZentaoGateway(
            profile,
            resolved.secret,
            concurrency=concurrency,
            transport=transport,
            session_vault=vault,
        )
        scope = content_digest(
            {
                "server": profile.base_url,
                "account": profile.account,
                "backend": profile.backend.value,
            }
        )
        store = OperationStore(Path(user_data_dir("zentao-cli")) / "operations", scope)
        bugs = create_bug_services(BugGateway(self._client), store)
        registry = OperationRegistry()
        bugs.register_operations(registry)
        catalog = CatalogService(CatalogGateway(self._client))
        work = create_work_services(self._client, store, catalog=catalog)
        work.register_operations(registry)
        self.application = ZentaoApplication(
            connection=self._client,
            bugs=bugs.query,
            bug_ops=bugs.operations,
            bug_creation=bugs.creation,
            catalog=catalog,
            files=FileService(self._client),
            raw=RawService(self._client),
            ops=OperationService(store, registry),
            tasks=work.tasks,
            task_writes=work.task_writes,
            efforts=work.efforts,
            effort_edits=work.effort_edits,
            daily=work.daily,
        )

    async def __aenter__(self) -> ZentaoApplication:
        await self._client.connect()
        return self.application

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        del exc_type, exc, traceback
        await self._client.close()


class _ProfileRepository:
    """Adapter boundary from ``application/profiles.py`` to ``adapters.config``."""

    def config_path(self) -> Path:
        return config_path()

    def load_profile(self, name: str | None = None) -> Profile:
        return load_profile(name)

    def list_profiles(self) -> list[str]:
        return list_profiles()

    def save_profile(self, profile: Profile, *, make_default: bool = False) -> Path:
        return save_profile(profile, make_default=make_default)

    def resolve_credential(self, profile: Profile, *, required: bool = True) -> ResolvedCredential:
        return resolve_credential(profile, required=required)


class _CredentialStore:
    """Adapter boundary from ``application/access.py`` to ``adapters.authentication``."""

    def store(self, profile: Profile, password: str) -> None:
        store_authentication(profile, password)

    def clear(self, profile: Profile) -> dict[str, bool]:
        return clear_authentication(profile)


def profile_service() -> ProfileService:
    """Wire the profile use cases to the concrete configuration adapter."""
    return ProfileService(_ProfileRepository())


def access_service() -> AccessService:
    """Wire the access use cases to the concrete credential, probe and runtime adapters."""
    return AccessService(
        credentials=_CredentialStore(),
        probe=probe,
        runtime_factory=ApplicationRuntime,
        resolve_credential=resolve_credential,
    )


__all__ = ["ApplicationRuntime", "access_service", "profile_service"]
