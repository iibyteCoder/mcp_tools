"""Single exception-to-command-error mapping."""

from __future__ import annotations

import click
import httpx
from filelock import Timeout
from pydantic import ValidationError

from zentao_cli.domain import (
    ApiError,
    AuthenticationError,
    CommandError,
    ConfigurationError,
    ExportError,
    SessionExpiredError,
    ZentaoError,
)
from zentao_cli.security import sanitize_text


def map_error(error: Exception) -> CommandError:
    if isinstance(error, CommandError):
        return error
    if isinstance(error, Timeout):
        return CommandError("OPERATION_BUSY", "同一操作正在其他进程执行，请稍后查看记录")
    if isinstance(error, (ValidationError, click.UsageError, UnicodeError)):
        return CommandError("INVALID_INPUT", "输入不符合命令或计划格式要求", exit_code=2)
    if isinstance(error, ConfigurationError):
        return CommandError("CONFIGURATION_ERROR", sanitize_text(str(error)), exit_code=2)
    if isinstance(error, SessionExpiredError):
        return CommandError(
            "SESSION_EXPIRED",
            sanitize_text(str(error)),
            details={"recovery": "run_auth_check_or_auth_store"},
            exit_code=3,
        )
    if isinstance(error, AuthenticationError):
        return CommandError("AUTHENTICATION_ERROR", sanitize_text(str(error)), exit_code=3)
    if isinstance(error, ApiError):
        return CommandError("API_ERROR", sanitize_text(str(error)), exit_code=4)
    if isinstance(error, ExportError):
        return CommandError("EXPORT_ERROR", sanitize_text(str(error)), exit_code=5)
    if isinstance(error, httpx.InvalidURL):
        return CommandError(
            "CONFIGURATION_ERROR",
            sanitize_text(f"HTTP 客户端地址无法解析，请检查 base_url 及代理环境变量：{error}"),
            exit_code=2,
        )
    if isinstance(error, httpx.TimeoutException):
        return CommandError("NETWORK_TIMEOUT", "禅道请求超时", retryable=True, exit_code=4)
    if isinstance(error, httpx.HTTPError):
        return CommandError("NETWORK_ERROR", sanitize_text(str(error)), retryable=True, exit_code=4)
    if isinstance(error, ZentaoError):
        return CommandError("ZENTAO_ERROR", sanitize_text(str(error)), exit_code=error.exit_code)
    if isinstance(error, BaseExceptionGroup):
        # Python 3.11 TaskGroup raises an ExceptionGroup; the CLI cares about the
        # underlying failure, not the wrapper, so map its first leaf exception.
        return map_error(_first_leaf(error))
    return CommandError("INTERNAL_ERROR", "CLI 内部错误", details={"type": type(error).__name__})


def _first_leaf(group: BaseExceptionGroup[BaseException]) -> Exception:
    current: BaseException = group
    while isinstance(current, BaseExceptionGroup):
        current = current.exceptions[0]
    if isinstance(current, Exception):
        return current
    return RuntimeError(f"unhandled base exception: {type(current).__name__}")


__all__ = ["map_error"]
