"""Conversation console visualizer.

The SDK's DefaultConversationVisualizer prints each event under a Rich Rule
header. fabriek's viz ConsoleCapture forces COLUMNS to MAX_LINE (8000) so
captured text is not hard-wrapped, and a Rule fills the console width, so
every header becomes an 8000-character line of box-drawing dashes. This
visualizer keeps the event blocks and swaps each Rule for its title as a
plain line.
"""

from __future__ import annotations

from openhands.sdk.conversation.visualizer.default import (
    DefaultConversationVisualizer,
)
from openhands.sdk.event.base import Event
from rich.console import Group
from rich.rule import Rule
from rich.text import Text


def _heading(rule: Rule) -> Text:
    """Render a rule's title without the rule line itself."""
    title = rule.title
    if isinstance(title, Text):
        return title.copy()
    return Text.from_markup(title, style=rule.style)


class NoRuleVisualizer(DefaultConversationVisualizer):
    """Event blocks with the horizontal rule replaced by a plain heading."""

    def on_event(self, event: Event) -> None:
        block = self._create_event_block(event)
        if block is None:
            return
        self._console.print(Group(*(
            _heading(renderable) if isinstance(renderable, Rule)
            else renderable
            for renderable in block.renderables
        )))
