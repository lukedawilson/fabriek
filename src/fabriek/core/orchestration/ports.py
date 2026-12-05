"""Ports the run aggregate depends on. The engine implements them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from fabriek.core.backend import BackendSession
from fabriek.core.run import RunSnapshot


@dataclass(frozen=True)
class PipelineRunRequest:
    """Identity a pipeline traversal needs; carries no routing decision."""

    run_id: str
    subject: str
    pipeline: str


class PipelineRunner(Protocol):
    """Traverse a pipeline using the shared run model and a live session.

    The graph (LangGraph) implements this port; the aggregate never parses
    stage routing itself.
    """

    def run(self, request: PipelineRunRequest,
            session: BackendSession) -> RunSnapshot: ...

    def cancel(self, run_id: str) -> None: ...
