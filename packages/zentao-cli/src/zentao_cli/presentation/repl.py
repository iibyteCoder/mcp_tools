"""简洁一致的交互式命令行展示层。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory
from rich.console import Console
from rich.table import Table


class ReplSkin:
    """统一交互式终端的横幅、提示符、帮助与反馈。"""

    def __init__(self, software: str, version: str) -> None:
        self.software = software
        self.version = version
        self.console = Console()

    def print_banner(self) -> None:
        self.console.print(f"[bold cyan]{self.software} CLI[/] [dim]v{self.version}[/]")
        self.console.print("输入 help 查看命令，输入 quit 退出。")

    def create_prompt_session(self) -> PromptSession[str]:
        history = Path.home() / ".zentao-cli-history"
        return PromptSession(history=FileHistory(str(history)))

    def get_input(self, session: PromptSession[str], **context: Any) -> str:
        suffix = f" [{context['context']}]" if context.get("context") else ""
        return session.prompt(f"zentao{suffix}> ").strip()

    def help(self, commands: dict[str, str]) -> None:
        table = Table("Command", "Purpose")
        for command, purpose in commands.items():
            table.add_row(command, purpose)
        self.console.print(table)

    def error(self, message: str) -> None:
        self.console.print(f"[red]✗[/] {message}")

    def success(self, message: str) -> None:
        self.console.print(f"[green]✓[/] {message}")

    def print_goodbye(self) -> None:
        self.console.print("[dim]禅道交互会话已结束。[/]")
