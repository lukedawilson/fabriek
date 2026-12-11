"""One ordered LogEvent stream per session.

Sequence numbers are strictly increasing per session. The stream ends only
when ``finish`` is called or raises the recorded public error after ``fail``.
Credential and step-environment values are redacted before emission.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator, Iterable, Mapping

from fabriek.plugin import LogEvent


def redaction_order(values: Iterable[str]) -> tuple[str, ...]:
    """Redaction values longest first.

    A shorter secret can be a suffix or substring of a longer one. Redacting
    the shorter value first would leave the unmatched remainder of the longer
    value in the message, so longer values must be replaced first.
    """
    return tuple(sorted({value for value in values if value},
                        key=lambda value: (-len(value), value)))


class LogStreamer:
    def __init__(self, console=None) -> None:
        self._console = console
        self._events: list[LogEvent] = []
        self._sequence = 0
        self._finished = False
        self._error: BaseException | None = None
        self._redactions: set[str] = set()
        self._lock = threading.Lock()

    def redact(self, values: Iterable[str]) -> None:
        for value in values:
            if value:
                self._redactions.add(str(value))

    def _scrub(self, message: str) -> str:
        for secret in redaction_order(self._redactions):
            if secret in message:
                message = message.replace(secret, "<redacted>")
        return message

    def emit(self, message: str, *, step: str | None = None,
             level: str = "info",
             payload: Mapping[str, object] | None = None) -> LogEvent:
        with self._lock:
            self._sequence += 1
            event = LogEvent(
                sequence=self._sequence,
                message=self._scrub(str(message)),
                timestamp=f"{time.time():.6f}",
                level=level,
                step=step,
                payload=payload,
            )
            self._events.append(event)
        if self._console:
            try:
                self._console(event.message)
            except Exception:
                pass
        return event

    async def stream(self) -> AsyncIterator[LogEvent]:
        index = 0
        while True:
            while index < len(self._events):
                yield self._events[index]
                index += 1
            if self._finished:
                if self._error is not None:
                    raise self._error
                return
            await asyncio.sleep(0.01)

    def finish(self) -> None:
        self._finished = True

    def fail(self, error: BaseException) -> None:
        self._error = error
        self._finished = True

    def retained(self) -> tuple[LogEvent, ...]:
        return tuple(self._events)
