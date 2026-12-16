"""Small public domain interface for zentao-cli."""

from zentao_cli.domain.access import (
    AuthenticationMethod,
    AuthenticationState,
    BackendName,
    BackendState,
    IdentitySummary,
    ProbeResult,
    Profile,
    normalize_base_url,
)
from zentao_cli.domain.capabilities import BackendCapabilities
from zentao_cli.domain.errors import (
    ApiError,
    AuthenticationError,
    CommandError,
    ConfigurationError,
    ErrorPayload,
    ExportError,
    SessionExpiredError,
    ZentaoError,
)
from zentao_cli.domain.evidence import (
    DownloadResult,
)
from zentao_cli.domain.results import CommandResult, ResponseMeta

__all__ = [
    "AuthenticationMethod",
    "AuthenticationState",
    "BackendName",
    "BackendState",
    "IdentitySummary",
    "ProbeResult",
    "Profile",
    "normalize_base_url",
    "BackendCapabilities",
    "ApiError",
    "AuthenticationError",
    "CommandError",
    "ConfigurationError",
    "ErrorPayload",
    "ExportError",
    "SessionExpiredError",
    "ZentaoError",
    "DownloadResult",
    "CommandResult",
    "ResponseMeta",
]
