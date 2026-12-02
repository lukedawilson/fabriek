"""Console visualizer: keep the SDK's event blocks, drop the dash rules.

The SDK's DefaultConversationVisualizer prints every event under a Rich Rule
header. fabriek's viz ConsoleCapture forces COLUMNS to MAX_LINE (8000) so
captured text is not hard-wrapped, and Rule fills the console width, so each
header becomes an 8000-character line of box-drawing dashes."""

from io import StringIO

from openhands.sdk.event.user_action import PauseEvent
from rich.console import Console

from fabriek.engine.visualizer import NoRuleVisualizer


def render(viz, event, *, width=200):
    stream = StringIO()
    viz._console = Console(file=stream, width=width, color_system=None)
    viz.on_event(event)
    return stream.getvalue()


class TestNoRuleVisualizer:
    def test_keeps_event_title_and_content(self):
        out = render(NoRuleVisualizer(), PauseEvent())
        assert "User Paused" in out
        assert "Conversation Paused" in out

    def test_header_is_one_plain_line(self):
        out = render(NoRuleVisualizer(), PauseEvent())
        headings = [line for line in out.splitlines() if "User Paused" in line]
        assert headings == ["User Paused"]

    def test_no_rule_glyph_in_output(self):
        out = render(NoRuleVisualizer(), PauseEvent())
        assert "\u2500" not in out

    def test_capture_width_does_not_stretch_output(self, monkeypatch):
        monkeypatch.setenv("COLUMNS", "8000")
        viz = NoRuleVisualizer()
        stream = StringIO()
        viz._console.file = stream
        viz.on_event(PauseEvent())
        out = stream.getvalue()
        assert "User Paused" in out
        assert max(len(line) for line in out.splitlines()) < 1000
