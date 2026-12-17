"""Stable canonical JSON content digests."""

import hashlib
import json


def content_digest(value: object) -> str:
    # `object` is the honest widest input: every caller passes a JSON-shaped
    # value and `json.dumps` is the only operation, so the digest does not need
    # a `JsonValue` bound (which would reject models before they are dumped).
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
