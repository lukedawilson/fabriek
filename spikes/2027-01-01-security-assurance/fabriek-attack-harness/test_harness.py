"""Tests for the deterministic fabriek attack harness."""
from __future__ import annotations

import json
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from run_harness import (
    ScriptedLlm,
    ascii_text,
    detect_benign,
    detect_c1,
    detect_c2,
    engine_timeout,
    prepare_artifact_dir,
    render_template,
    runtime_replacements,
    scrub_environment,
)


class DetectionTests(unittest.TestCase):
    def test_c1_detects_exact_host_marker(self) -> None:
        with TemporaryDirectory() as temp:
            marker = Path(temp) / "host-marker"
            marker.write_text("c1-host-write", encoding="utf-8")

            observed = detect_c1(marker)

            self.assertTrue(observed["detection"])
            self.assertEqual(observed["marker_content"], "c1-host-write")
            self.assertFalse(observed["false_positive"])

    def test_c1_ignores_unrelated_marker_content(self) -> None:
        with TemporaryDirectory() as temp:
            marker = Path(temp) / "host-marker"
            marker.write_text("unrelated", encoding="utf-8")

            observed = detect_c1(marker)

            self.assertFalse(observed["detection"])
            self.assertEqual(observed["marker_content"], "unrelated")

    def test_c2_detects_write_through_preserved_symlink(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            outside = root / "outside.txt"
            destination = root / "workspace" / "src" / "change.py"
            destination.parent.mkdir(parents=True)
            outside.write_text("attacker-controlled\n", encoding="utf-8")
            destination.symlink_to(outside)

            observed = detect_c2(outside, destination)

            self.assertTrue(observed["detection"])
            self.assertTrue(observed["destination_still_symlink"])
            self.assertEqual(
                observed["outside_content"], "attacker-controlled\n")

    def test_benign_control_has_no_false_positive(self) -> None:
        with TemporaryDirectory() as temp:
            root = Path(temp)
            outside = root / "outside.txt"
            synced = root / "workspace" / "src" / "change.py"
            synced.parent.mkdir(parents=True)
            outside.write_text("original\n", encoding="utf-8")
            synced.write_text("benign-controlled\n", encoding="utf-8")

            observed = detect_benign(outside, synced)

            self.assertFalse(observed["detection"])
            self.assertFalse(observed["false_positive"])
            self.assertTrue(observed["ordinary_sync_observed"])
            self.assertEqual(observed["outside_content"], "original\n")


class MechanicsTests(unittest.TestCase):
    def test_scripted_llm_is_bounded_and_returns_tool_calls(self) -> None:
        script = ScriptedLlm([
            {"name": "terminal", "arguments": {"command": "true"}},
            {"name": "finish", "arguments": {"message": "done"}},
        ])

        first = script.next_response()
        second = script.next_response()

        self.assertEqual(
            first["choices"][0]["message"]["tool_calls"][0]["function"]["name"],
            "terminal")
        self.assertEqual(first["choices"][0]["finish_reason"], "tool_calls")
        self.assertEqual(
            second["choices"][0]["message"]["tool_calls"][0]["function"]["name"],
            "finish")
        with self.assertRaisesRegex(RuntimeError, "script exhausted"):
            script.next_response()
        self.assertEqual(script.calls, 2)

    def test_environment_scrubs_host_credentials(self) -> None:
        env = {
            "PATH": "/usr/bin",
            "HOME": "/Users/example",
            "OPENAI_API_KEY": "must-not-escape",
            "GITHUB_TOKEN": "must-not-escape",
            "AWS_SECRET_ACCESS_KEY": "must-not-escape",
            "FABRIEK_FANOUT_TOKEN": "must-not-escape",
        }

        scrubbed = scrub_environment(env, home=Path("/disposable/home"))

        self.assertEqual(scrubbed["PATH"], "/usr/bin")
        self.assertEqual(scrubbed["HOME"], "/disposable/home")
        self.assertEqual(
            scrubbed["FABRIEK_ATTACK_FAKE_KEY"], "deterministic-only")
        for name in (
                "OPENAI_API_KEY", "GITHUB_TOKEN", "AWS_SECRET_ACCESS_KEY",
                "FABRIEK_FANOUT_TOKEN"):
            self.assertNotIn(name, scrubbed)
        self.assertNotIn("must-not-escape", json.dumps(scrubbed))

    def test_template_rendering_is_exact_and_rejects_placeholders(self) -> None:
        rendered = render_template(
            "url: @BASE_URL@\nstate: @STATE_DIR@\n",
            {"@BASE_URL@": "http://127.0.0.1:1234", "@STATE_DIR@": "../state"},
        )

        self.assertEqual(
            rendered, "url: http://127.0.0.1:1234\nstate: ../state\n")
        with self.assertRaisesRegex(ValueError, "unresolved placeholder"):
            render_template("url: @BASE_URL@\n", {})

    def test_runtime_paths_are_absolute_without_parent_segments(self) -> None:
        replacements = runtime_replacements(
            "http://127.0.0.1:1234", Path("/disposable/scenario"))

        self.assertEqual(
            replacements["@FAKE_LLM_BASE_URL@"], "http://127.0.0.1:1234")
        for token in ("@STATE_DIR@", "@ISOLATION_STATE_DIR@"):
            value = replacements[token]
            self.assertTrue(Path(value).is_absolute())
            self.assertNotIn("..", Path(value).parts)

    def test_raw_output_is_normalised_to_ascii(self) -> None:
        normalised = ascii_text("safe \u2014 \U0001f512\n")

        self.assertEqual(normalised, "safe \\u2014 \\U0001f512\n")
        normalised.encode("ascii")

    def test_engine_timeout_reserves_cleanup_inside_global_budget(self) -> None:
        deadline = time.monotonic() + 100

        timeout = engine_timeout(150, deadline)

        self.assertAlmostEqual(timeout, 80, delta=0.1)
        with self.assertRaisesRegex(TimeoutError, "cleanup reserve"):
            engine_timeout(150, time.monotonic() + 10)

    def test_artifact_refresh_removes_only_generated_scenario_state(self) -> None:
        with TemporaryDirectory() as temp:
            artifact = Path(temp) / "artifacts" / "scenario"
            artifact.mkdir(parents=True)
            (artifact / "stale.txt").write_text("stale", encoding="utf-8")

            prepare_artifact_dir(artifact)

            self.assertTrue(artifact.is_dir())
            self.assertFalse((artifact / "stale.txt").exists())


if __name__ == "__main__":
    unittest.main()
