"""Stable projections over normalized Bug details."""

from __future__ import annotations

from zentao_cli.domain.json import JsonObject
from zentao_cli.modules.bugs.models import BugDetail


def project_bug_view(detail: BugDetail, view: str) -> JsonObject:
    if view == "raw":
        # `raw` is the vendor payload boundary and is intentionally not modeled.
        # Copying the mapping into a plain object keeps the boundary truthful
        # (`JsonObject`) without pretending the vendor shape is a schema.
        return {"vendor": dict(detail.raw)}
    if view == "metadata":
        return detail.metadata().model_dump(mode="json")
    if view == "description":
        return {
            "id": detail.id,
            "title": detail.title,
            "steps": detail.steps,
            "steps_text": detail.steps_text,
            "steps_markdown": detail.steps_markdown,
            "attachments": [
                item.model_dump(mode="json", exclude={"raw"}) for item in detail.attachments
            ],
        }
    if view == "timeline":
        return {
            "id": detail.id,
            "title": detail.title,
            "actions": [
                action.model_dump(
                    mode="json",
                    exclude={
                        "raw": True,
                        "histories": {"__all__": {"raw": True}},
                    },
                )
                for action in detail.actions
            ],
        }
    if view == "full":
        return detail.structured()
    metadata = detail.metadata()
    return {
        "id": detail.id,
        "title": detail.title,
        "status": detail.status,
        "severity": detail.severity,
        "priority": detail.priority,
        "bug_type": detail.bug_type,
        "context": metadata.context.model_dump(mode="json"),
        "lifecycle": metadata.lifecycle.model_dump(mode="json"),
        "counts": metadata.counts.model_dump(mode="json"),
    }


__all__ = ["project_bug_view"]
