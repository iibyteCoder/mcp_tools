"""Presentation context; composition is injected at one seam."""

from __future__ import annotations

from dataclasses import dataclass

from zentao_cli.domain import Profile


@dataclass(slots=True)
class AppContext:
    profile: Profile
    json_mode: bool
    concurrency: int


__all__ = ["AppContext"]
