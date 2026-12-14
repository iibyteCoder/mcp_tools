"""Small public package interface for zentao-cli."""

from zentao_cli.domain import CommandError, CommandResult
from zentao_cli.version import __version__

__all__ = ["CommandError", "CommandResult", "__version__"]
