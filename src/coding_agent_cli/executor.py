"""Execution contract for running driver launches outside the local process."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from ._transport import TransportOutcome


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecSpec:
    argv: tuple[str, ...]
    stdin: bytes | None
    env: Mapping[str, str]
    cwd: Path
    tmp: Path
    read_back: tuple[Path, ...]
    timeout_s: float | None
    idle_timeout_s: float | None
    max_line_bytes: int


@dataclass(frozen=True, slots=True, kw_only=True)
class ExecOutcome(TransportOutcome):
    read_back: Mapping[Path, bytes] = field(default_factory=dict)


class Executor(Protocol):
    async def which(self, name: str, env: Mapping[str, str]) -> str | None: ...

    async def run(
        self,
        spec: ExecSpec,
        on_line: Callable[[Literal["stdout", "stderr"], str], Awaitable[None]],
        *,
        cancel: asyncio.Event | None,
        on_spawn: Callable[[int], Awaitable[None] | None] | None,
    ) -> ExecOutcome: ...


__all__ = ["ExecOutcome", "ExecSpec", "Executor"]
