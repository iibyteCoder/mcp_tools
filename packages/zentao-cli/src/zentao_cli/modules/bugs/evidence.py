"""Transactional bug evidence use case."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Protocol

from zentao_cli.adapters.files import replace_with_retry
from zentao_cli.domain import DownloadResult, Profile
from zentao_cli.domain.access import BackendName
from zentao_cli.modules.bugs.constants import EXPORT_ATTACHMENT_ATTEMPTS
from zentao_cli.modules.bugs.enums import (
    BugExportArtifactSuffix,
    BugExportDirectory,
    BugExportDocument,
    BugExportSchema,
)
from zentao_cli.modules.bugs.evidence_models import (
    AttachmentFailure,
    BatchExportResult,
    BatchFailure,
    BugExportManifest,
    ExportedAttachment,
    ExportResult,
)
from zentao_cli.modules.bugs.export_transaction import ExportTransaction
from zentao_cli.modules.bugs.models import BugDetail
from zentao_cli.rendering.bugs import render_bug_documents
from zentao_cli.security import sanitize_external, sanitize_text


class EvidenceGateway(Protocol):
    profile_config: Profile
    concurrency: int

    @property
    def backend_name(self) -> str: ...

    async def bug(self, bug_id: int) -> BugDetail: ...

    async def download_file(
        self, file_id: int, extension: str, destination: Path
    ) -> DownloadResult: ...


def _write_text(path: Path, content: str) -> None:
    temporary = path.with_name(f".{path.name}{BugExportArtifactSuffix.STAGING}")
    try:
        temporary.write_text(sanitize_text(content), encoding="utf-8", newline="\n")
        replace_with_retry(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


async def export_bug(
    client: EvidenceGateway,
    bug_id: int,
    output_root: Path,
    *,
    download_attachments: bool = True,
    overwrite: bool = False,
) -> ExportResult:
    """事务式导出一个完整 Bug；失败不会留下半成品资料包。"""
    detail = await client.bug(bug_id)
    relative_files: list[Path] = []
    references = detail.attachments if download_attachments else ()
    with ExportTransaction(output_root, bug_id, overwrite=overwrite) as transaction:
        target = transaction.stage
        documents = {
            **render_bug_documents(detail),
            BugExportDocument.METADATA: json.dumps(
                sanitize_external(
                    detail.metadata().model_dump(
                        mode="json", exclude={"attachments": {"__all__": {"raw"}}}
                    )
                ),
                ensure_ascii=False,
                indent=2,
            ),
            BugExportDocument.RAW: json.dumps(
                sanitize_external(detail.raw), ensure_ascii=False, indent=2
            ),
        }
        for name, content in documents.items():
            _write_text(target / name, content)
            relative_files.append(Path(name))

        downloaded: list[ExportedAttachment | None] = [None] * len(references)
        attachment_failures: list[AttachmentFailure | None] = [None] * len(references)
        attachments_dir = target / BugExportDirectory.ATTACHMENTS
        attachments_dir.mkdir(parents=True, exist_ok=True)

        async def download(index: int) -> None:
            reference = references[index]
            path = attachments_dir / f"{reference.id}.{reference.extension}"
            temporary = path.with_name(
                f".{path.name}{BugExportArtifactSuffix.ATTACHMENT_DOWNLOAD}"
            )
            for attempt in range(EXPORT_ATTACHMENT_ATTEMPTS):
                try:
                    result = await client.download_file(
                        reference.id, reference.extension, temporary
                    )
                    attachment = ExportedAttachment(
                        id=reference.id,
                        extension=reference.extension,
                        title=reference.title,
                        sources=reference.sources,
                        content_type=result.content_type,
                        size=result.size,
                        path=path.relative_to(target).as_posix(),
                    )
                    replace_with_retry(temporary, path)
                    downloaded[index] = attachment
                    return
                except Exception as error:
                    if attempt == EXPORT_ATTACHMENT_ATTEMPTS - 1:
                        attachment_failures[index] = AttachmentFailure(
                            id=reference.id,
                            extension=reference.extension,
                            error_type=type(error).__name__,
                            message=sanitize_text(str(error)),
                        )
                finally:
                    temporary.unlink(missing_ok=True)

        if references:
            async with asyncio.TaskGroup() as group:
                for index in range(len(references)):
                    group.create_task(download(index))
            relative_files.extend(
                Path(item.path) for item in downloaded if item is not None
            )

        _write_text(
            target / BugExportDocument.MANIFEST,
            BugExportManifest(
                schema=BugExportSchema.V7,
                bug_id=bug_id,
                source=client.profile_config.base_url,
                backend=BackendName(client.backend_name),
                documents=tuple(documents),
                attachments=tuple(item for item in downloaded if item is not None),
                attachment_failures=tuple(
                    item for item in attachment_failures if item is not None
                ),
            ).model_dump_json(by_alias=True, indent=2),
        )
        relative_files.append(Path(BugExportDocument.MANIFEST))
        transaction.commit()

    return ExportResult(
        bug_id=bug_id,
        output_dir=transaction.target,
        files=tuple(transaction.target / item for item in relative_files),
        attachments=sum(item is not None for item in downloaded),
        failed_attachments=tuple(item for item in attachment_failures if item is not None),
    )


async def export_bugs(
    client: EvidenceGateway,
    bug_ids: tuple[int, ...],
    output_root: Path,
    *,
    download_attachments: bool = True,
    overwrite: bool = False,
) -> BatchExportResult:
    """有界并发导出多个 Bug，并独立记录每个失败项。"""
    semaphore = asyncio.Semaphore(client.concurrency)
    succeeded: list[ExportResult | None] = [None] * len(bug_ids)
    failed: list[BatchFailure | None] = [None] * len(bug_ids)

    async def run(index: int, bug_id: int) -> None:
        try:
            async with semaphore:
                succeeded[index] = await export_bug(
                    client,
                    bug_id,
                    output_root,
                    download_attachments=download_attachments,
                    overwrite=overwrite,
                )
        except Exception as error:  # 批处理必须保留其他 Bug 的结果。
            messages = (
                [str(item) for item in error.exceptions]
                if isinstance(error, BaseExceptionGroup)
                else [str(error)]
            )
            failed[index] = BatchFailure(
                bug_id=bug_id,
                error_type=type(error).__name__,
                message=sanitize_text("; ".join(message for message in messages if message)),
            )

    async with asyncio.TaskGroup() as group:
        for index, bug_id in enumerate(bug_ids):
            group.create_task(run(index, bug_id))
    return BatchExportResult(
        succeeded=tuple(item for item in succeeded if item is not None),
        failed=tuple(item for item in failed if item is not None),
    )


__all__ = ["export_bug", "export_bugs"]
