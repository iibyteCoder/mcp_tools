"""Profile use cases over the narrow configuration-repository port."""

from __future__ import annotations

from zentao_cli.application.ports import ProfileRepositoryPort
from zentao_cli.domain import BackendName, Profile, normalize_base_url
from zentao_cli.domain.json import JsonObject


class ProfileService:
    """Load, resolve and persist profiles without knowing where they are stored."""

    def __init__(self, repository: ProfileRepositoryPort) -> None:
        self._repository = repository

    def list(self) -> list[str]:
        return self._repository.list_profiles()

    def path(self) -> str:
        return str(self._repository.config_path())

    def effective(
        self,
        *,
        name: str | None,
        base_url: str | None,
        account: str | None,
        backend: str | None,
        timeout: float | None,
        verify_tls: bool | None,
    ) -> Profile:
        """Combine the saved profile with explicit command-line overrides."""
        profile = self._repository.load_profile(name)
        return Profile(
            name=profile.name,
            base_url=normalize_base_url(base_url) if base_url else profile.base_url,
            account=account or profile.account,
            backend=BackendName(backend) if backend else profile.backend,
            timeout=timeout if timeout is not None else profile.timeout,
            verify_tls=verify_tls if verify_tls is not None else profile.verify_tls,
        )

    def show(self, profile: Profile) -> JsonObject:
        credential = self._repository.resolve_credential(profile, required=False)
        return {
            "profile": profile.name,
            "base_url": profile.base_url,
            "account": profile.account,
            "backend": profile.backend,
            "timeout": profile.timeout,
            "verify_tls": profile.verify_tls,
            "config_path": str(self._repository.config_path()),
            "credential_source": credential.source.value,
            "credential_available": credential.available,
        }

    def save(self, profile: Profile, *, make_default: bool = False) -> JsonObject:
        path = self._repository.save_profile(profile, make_default=make_default)
        return {"saved": str(path), "profile": profile.name}


__all__ = ["ProfileService"]
