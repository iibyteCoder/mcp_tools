"""Connection-adjacent file transfer and diagnostic raw reads."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from zentao_cli.application.ports import ConnectionReadPort
from zentao_cli.domain import ConfigurationError, DownloadResult
from zentao_cli.domain.json import parse_json_value
from zentao_cli.platform.raw import RawResult, RawView, shape_raw


class FileService:
    def __init__(self, connection: ConnectionReadPort) -> None:
        self.connection = connection

    async def download(self, file_id: int, extension: str, output: Path) -> DownloadResult:
        return await self.connection.read(
            lambda backend: backend.download_file(file_id, extension, output)
        )


class RawService:
    def __init__(self, connection: ConnectionReadPort) -> None:
        self.connection = connection

    async def get(
        self,
        path: str,
        params: Mapping[str, str],
        *,
        view: RawView,
        pointers: tuple[str, ...] = (),
        max_bytes: int | None = None,
    ) -> RawResult:
        if "://" in path or path.startswith("//"):
            raise ConfigurationError("raw 路径必须相对于已配置的禅道根地址")
        value = await self.connection.read(lambda backend: backend.raw_get(path, params))
        return shape_raw(parse_json_value(value), view=view, pointers=pointers, max_bytes=max_bytes)
