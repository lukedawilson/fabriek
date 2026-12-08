"""One ordered, retained, mandatory log stream per session."""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable, Iterable, Mapping

from fabriek.plugin import JsonValue, LogEvent


class LogStreamer:
    def __init__(self, console: Callable[[str], None] | None = None) -> None:
        self._console = console
        self._events: list[LogEvent] = []
        self._sequence = 0
        self._finished = False
        self._error: BaseException | None = None
        self._redactions: list[str] = []
        self._changed: asyncio.Event | None = None

    def redact(self, values: Iterable[str]) -> None:
        changed = False
        for value in values:
            if value and value not in self._redactions:
                self._redactions.append(value)
                changed = True
        if changed:
            self._redactions.sort(key=len, reverse=True)

    def scrub(self, message: str) -> str:
        scrubbed = message
        for value in self._redactions:
            scrubbed = scrubbed.replace(value, "<redacted>")
        return scrubbed

    def _scrub(self, message: str) -> str:
        return self.scrub(message)

    def _signal(self) -> None:
        if self._changed is not None:
            self._changed.set()

    def emit(self, message: str, *, step: str | None = None,
             level: str = "info",
             payload: Mapping[str, JsonValue] | None = None) -> LogEvent:
        self._sequence += 1
        event = LogEvent(
            sequence=self._sequence,
            message=self._scrub(message),
            timestamp=f"{time.time():.6f}",
            level=level,
            step=step,
            payload=payload,
        )
        self._events.append(event)
        if self._console is not None and message:
            self._console(event.message)
        self._signal()
        return event

    def retained(self) -> tuple[LogEvent, ...]:
        return tuple(self._events)

    def finish(self) -> None:
        self._finished = True
        self._signal()

    def fail(self, error: BaseException) -> None:
        self._error = error
        self._finished = True
        self._signal()

    async def stream(self) -> AsyncIterator[LogEvent]:
        if self._changed is None:
            self._changed = asyncio.Event()
        index = 0
        while True:
            while index < len(self._events):
                yield self._events[index]
                index += 1
            if self._finished:
                if self._error is not None:
                    raise self._error
                return
            self._changed.clear()
            if index < len(self._events) or self._finished:
                continue
            await self._changed.wait()
