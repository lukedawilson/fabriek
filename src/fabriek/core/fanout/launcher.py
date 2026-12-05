"""Fanout launcher port.

The local parent/child process launcher implements this port. The aggregate
and this port never decide entry state on their own: the launcher reports
observations and the aggregate records transitions.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from .model import FanoutEntry, FanoutEntryState


@dataclass(frozen=True)
class FanoutLaunchRequest:
    fanout_id: str
    backend_name: str
    entries: Sequence[FanoutEntry] = ()


@dataclass
class FanoutHandle:
    token: str
    live: bool = True


@dataclass(frozen=True)
class FanoutObservation:
    """One observation of child progress."""

    finished: bool = False
    entry_states: dict[tuple[str, str], FanoutEntryState] = field(
        default_factory=dict)


class FanoutLauncher(Protocol):
    def launch(self, request: FanoutLaunchRequest) -> FanoutHandle: ...

    def observe(self, handle: FanoutHandle) -> FanoutObservation: ...

    def cancel(self, handle: FanoutHandle, reason: str) -> None: ...
