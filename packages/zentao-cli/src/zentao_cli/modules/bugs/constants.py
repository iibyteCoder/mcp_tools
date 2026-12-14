"""Evidence limits shared by validation, adapters and capability discovery."""

from typing import Final

MAX_EVIDENCE_FILES: Final = 10
MAX_EVIDENCE_BYTES: Final = 10 * 1024 * 1024
EVIDENCE_EXTENSION: Final = "png"
PNG_SIGNATURE: Final = b"\x89PNG\r\n\x1a\n"
EXPORT_ATTACHMENT_ATTEMPTS: Final = 2
