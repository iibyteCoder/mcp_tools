"""Public external-system adapter interface."""

from .authentication import (
    SessionVault,
    build_session_vault,
    clear_authentication,
    store_authentication,
)
from .config import (
    ResolvedCredential,
    config_path,
    list_profiles,
    load_profile,
    resolve_credential,
    save_profile,
)
from .gateway import ZentaoGateway
from .http import (
    CONTENT_TYPE_HEADER,
    FORM_CONTENT_TYPE,
    JSON_MEDIA_TYPE,
    decode_json,
    decode_legacy_envelope,
    raise_http,
    utf8_form,
)
from .legacy import LegacySessionBackend
from .ports import BackendPort, LegacySessionPort, RestSessionPort
from .probing import probe
from .rest import RestV1Backend

__all__ = [
    "BackendPort",
    "CONTENT_TYPE_HEADER",
    "FORM_CONTENT_TYPE",
    "JSON_MEDIA_TYPE",
    "LegacySessionBackend",
    "LegacySessionPort",
    "ResolvedCredential",
    "RestSessionPort",
    "RestV1Backend",
    "SessionVault",
    "ZentaoGateway",
    "build_session_vault",
    "clear_authentication",
    "config_path",
    "decode_json",
    "decode_legacy_envelope",
    "list_profiles",
    "load_profile",
    "probe",
    "raise_http",
    "resolve_credential",
    "save_profile",
    "store_authentication",
    "utf8_form",
]
