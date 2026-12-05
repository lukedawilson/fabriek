"""Notification seam with a Teams webhook provider (unit 6, FR-6.13).

Notifications fire on run completed, run failed, and gate waiting for review.
The webhook URL is a per-tenant secret resolved at worker runtime and never
stored in the pipeline config. Delivery failure is loud-logged and never
changes the run outcome.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from dataclasses import dataclass
from typing import Any, Callable

logger = logging.getLogger("fabriek.cluster.notify")

RUN_COMPLETED = "run_completed"
RUN_FAILED = "run_failed"
GATE_WAITING_REVIEW = "gate_waiting_review"
EVENT_TYPES = (RUN_COMPLETED, RUN_FAILED, GATE_WAITING_REVIEW)

_TITLES = {
    RUN_COMPLETED: "fabriek run completed",
    RUN_FAILED: "fabriek run failed",
    GATE_WAITING_REVIEW: "fabriek gate waiting for review",
}


class NotificationError(RuntimeError):
    """A notification could not be rendered or delivered."""


def render_message_card(*, event_type: str, run: dict[str, Any],
                        viz_url: str | None = None) -> dict[str, Any]:
    """Render an Office 365 connector message card for one event."""
    if event_type not in EVENT_TYPES:
        raise NotificationError(f"unknown notification event: {event_type}")
    facts = [
        {"name": "Run", "value": str(run.get("run_id", "unknown"))},
        {"name": "Repo", "value": str(run.get("repo_url", "unknown"))},
        {"name": "Ref", "value": str(run.get("git_ref", "unknown"))},
        {"name": "Outcome", "value": str(run.get("state", "unknown"))},
        {"name": "Branch", "value": str(run.get("branch") or "not pushed")},
    ]
    card: dict[str, Any] = {
        "@type": "MessageCard",
        "@context": "https://schema.org/extensions",
        "summary": _TITLES[event_type],
        "themeColor": "2F5597" if event_type != RUN_FAILED else "C00000",
        "title": _TITLES[event_type],
        "sections": [{"facts": facts}],
    }
    if viz_url:
        card["potentialAction"] = [{
            "@type": "OpenUri",
            "name": "Open live view",
            "targets": [{"os": "default", "uri": viz_url}],
        }]
    return card


@dataclass
class DeliveryResult:
    event_type: str
    delivered: bool
    detail: str | None = None


def _default_opener(request: urllib.request.Request) -> Any:
    return urllib.request.urlopen(request, timeout=15)


class TeamsNotifier:
    def __init__(self, webhook_url: str, *,
                 opener: Callable[[urllib.request.Request], Any] | None = None,
                 log: logging.Logger | None = None):
        if not webhook_url:
            raise NotificationError("the Teams webhook URL is not configured")
        self.webhook_url = webhook_url
        self._opener = opener or _default_opener
        self._log = log or logger

    def notify(self, *, event_type: str, run: dict[str, Any],
               viz_url: str | None = None) -> DeliveryResult:
        card = render_message_card(event_type=event_type, run=run,
                                   viz_url=viz_url)
        data = json.dumps(card).encode("utf-8")
        try:
            # Construction is inside the try: a malformed webhook URL raises
            # ValueError here, and that must stay a sanitized delivery
            # failure instead of escaping with the secret in the message.
            request = urllib.request.Request(
                self.webhook_url, data=data, method="POST",
                headers={"Content-Type": "application/json"})
            with self._opener(request) as response:
                response.read()
        except Exception as exc:  # noqa: BLE001 - loud-log, outcome unchanged
            # Log only the exception class: the exception text can carry the
            # webhook secret.
            self._log.error(
                "teams notification failed for run %s (%s): %s",
                run.get("run_id"), event_type, type(exc).__name__)
            return DeliveryResult(event_type, False, "delivery failed")
        return DeliveryResult(event_type, True)
