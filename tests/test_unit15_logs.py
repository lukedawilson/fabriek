"""Ordered, retained, redacted log stream."""

from __future__ import annotations

import asyncio

import pytest

from fabriek_kubernetes.execution.logs import LogStreamer


def _collect(streamer):
    async def run():
        return [event async for event in streamer.stream()]
    return asyncio.run(run())


def test_sequence_is_strictly_increasing():
    streamer = LogStreamer()
    streamer.emit("one")
    streamer.emit("two")
    streamer.emit("three")
    streamer.finish()
    events = _collect(streamer)
    assert [e.sequence for e in events] == [1, 2, 3]
    assert [e.message for e in events] == ["one", "two", "three"]


def test_values_are_redacted():
    streamer = LogStreamer()
    streamer.redact(["super-secret"])
    event = streamer.emit("token is super-secret here")
    assert "super-secret" not in event.message
    assert "<redacted>" in event.message


def test_redaction_order_puts_longer_values_first():
    from fabriek_kubernetes.execution.logs import redaction_order

    assert redaction_order(["abc", "abcdef"]) == ("abcdef", "abc")


def test_overlapping_values_redact_the_longer_secret_whole():
    streamer = LogStreamer()
    streamer.redact(["abc", "abcdef"])
    event = streamer.emit("token abcdef end")
    assert event.message == "token <redacted> end"


def test_failed_stream_raises_after_events():
    streamer = LogStreamer()
    streamer.emit("before failure")
    streamer.fail(RuntimeError("boom"))
    with pytest.raises(RuntimeError):
        _collect(streamer)
