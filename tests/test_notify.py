"""Notification rendering and delivery-failure semantics (unit 6, step 6)."""

from __future__ import annotations

import logging

from fabriek.cluster.notify import (GATE_WAITING_REVIEW, RUN_COMPLETED,
                                    RUN_FAILED, NotificationError,
                                    TeamsNotifier, render_message_card)


def _run():
    return {"run_id": "r1", "repo_url": "https://example.test/repo",
            "git_ref": "main", "state": "COMPLETED",
            "branch": "loop/fanout/r1"}


def test_message_card_carries_run_facts_and_viz_link():
    card = render_message_card(event_type=RUN_COMPLETED, run=_run(),
                               viz_url="http://viz/runs/r1")
    assert card["@type"] == "MessageCard"
    assert card["title"] == "fabriek run completed"
    facts = {fact["name"]: fact["value"] for fact in card["sections"][0]["facts"]}
    assert facts["Run"] == "r1"
    assert facts["Outcome"] == "COMPLETED"
    assert card["potentialAction"][0]["targets"][0]["uri"] == (
        "http://viz/runs/r1")


def test_failed_event_uses_the_failure_colour():
    assert render_message_card(event_type=RUN_FAILED, run=_run())[
        "themeColor"] == "C00000"


def test_unknown_event_is_refused():
    try:
        render_message_card(event_type="nope", run=_run())
    except NotificationError as exc:
        assert "nope" in str(exc)
    else:
        raise AssertionError("unknown event should raise")


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def read(self):
        return b"1"


def test_delivery_failure_is_logged_and_does_not_raise(caplog):
    def broken(_request):
        raise OSError("webhook down")

    notifier = TeamsNotifier("http://webhook", opener=broken)
    with caplog.at_level(logging.ERROR):
        result = notifier.notify(event_type=GATE_WAITING_REVIEW, run=_run())
    assert result.delivered is False
    assert "teams notification failed" in caplog.text


def test_delivery_success():
    notifier = TeamsNotifier("http://webhook", opener=lambda _r: _Response())
    assert notifier.notify(event_type=RUN_COMPLETED, run=_run()).delivered


SENTINEL_WEBHOOK = "SENTINEL-WEBHOOK-do-not-log"


def test_delivery_failure_sanitizes_the_exception_text(caplog):
    def broken(_request):
        raise OSError(f"cannot reach {SENTINEL_WEBHOOK}")

    notifier = TeamsNotifier("http://webhook", opener=broken)
    with caplog.at_level(logging.ERROR):
        result = notifier.notify(event_type=GATE_WAITING_REVIEW, run=_run())
    assert result.delivered is False
    assert result.detail == "delivery failed"
    assert "teams notification failed" in caplog.text
    assert "OSError" in caplog.text
    assert SENTINEL_WEBHOOK not in caplog.text
    assert SENTINEL_WEBHOOK not in (result.detail or "")


def test_malformed_webhook_url_is_sanitized(caplog):
    notifier = TeamsNotifier(f"{SENTINEL_WEBHOOK} not a url")
    with caplog.at_level(logging.ERROR):
        result = notifier.notify(event_type=RUN_COMPLETED, run=_run())
    assert result.delivered is False
    assert result.detail == "delivery failed"
    assert "teams notification failed" in caplog.text
    assert "ValueError" in caplog.text
    assert SENTINEL_WEBHOOK not in caplog.text
    assert SENTINEL_WEBHOOK not in (result.detail or "")
