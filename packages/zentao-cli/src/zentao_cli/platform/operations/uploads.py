"""Sequential file uploads journaled as their own operation steps.

Uploads are the one write step with a process-local session (the ZenTao album
ID): the ID is generated here, never persisted and never exposed, so a crashed
upload session can only be verified, never replayed.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from uuid import uuid4

from zentao_cli.domain import CommandError
from zentao_cli.domain.json import JsonObject, parse_json_object
from zentao_cli.platform.operations.models import (
    JournalRecord,
    OperationError,
    OperationState,
    StepKind,
    StepState,
    UploadedFile,
)
from zentao_cli.platform.operations.store import OperationStore
from zentao_cli.security import sanitize_text

UploadCall = Callable[[str, bytes, str], Awaitable[JsonObject]]
PendingUpload = tuple[str, bytes]


class UploadStepRunner:
    """Uploads one frozen byte sequence per step and journals every attempt."""

    def __init__(self, store: OperationStore) -> None:
        self.store = store

    async def run(
        self,
        record: JournalRecord,
        files: Sequence[PendingUpload],
        upload: UploadCall,
    ) -> str:
        uid = uuid4().hex  # Album ID is process-local; never persisted or exposed.
        uploaded_files = record["uploaded"]
        for index, (name, content) in enumerate(files):
            step = f"{StepKind.UPLOAD}:{index}"
            record["state"] = OperationState.RUNNING
            record["steps"][step] = {"state": StepState.SENDING}
            self.store.save(record)
            try:
                uploaded = UploadedFile.model_validate(
                    await upload(name, content, uid)
                ).serialized()
            except Exception as error:
                record["state"] = (
                    OperationState.PARTIALLY_APPLIED
                    if uploaded_files
                    else OperationState.UNKNOWN
                )
                record["steps"][step] = {"state": StepState.UNKNOWN}
                self.store.save(record)
                raise CommandError(
                    OperationError.WRITE_PARTIALLY_APPLIED
                    if uploaded_files
                    else OperationError.OUTCOME_UNKNOWN,
                    "图片上传未完整确认；未提交备注，不能自动重传",
                    details={
                        "operation_id": record["operation_id"],
                        "uploaded": uploaded_files,
                        "error_type": type(error).__name__,
                        "reason": sanitize_text(str(error)),
                        "comment_submitted": False,
                        "recovery": "verify",
                    },
                ) from None
            uploaded_files.append(uploaded)
            record["steps"][step] = {
                "state": StepState.CONFIRMED,
                "result": parse_json_object(uploaded),
            }
            self.store.save(record)
        return uid


__all__ = ["PendingUpload", "UploadCall", "UploadStepRunner"]
