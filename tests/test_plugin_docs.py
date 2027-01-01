"""Unit-14: the public plugin API documentation surface."""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC = REPO / "docs" / "plugin-api.md"

REQUIRED = (
    "Public import surface",
    "Version policy",
    "Registration",
    "Lifecycle",
    "Log stream",
    "Capabilities",
    "Value types and error taxonomy",
    "Configuration and authentication",
    "Cancellation and cleanup",
    "Conformance",
    "Packaging and selection",
    "Trust boundary",
    "Building a remote backend",
)


def test_doc_exists_and_is_ascii():
    text = DOC.read_text(encoding="utf-8")
    assert all(ord(char) < 128 for char in text)


def test_doc_covers_every_required_section():
    text = DOC.read_text(encoding="utf-8").lower()
    for section in REQUIRED:
        assert section.lower() in text, section


def test_doc_shows_the_cli_examples_and_public_imports():
    text = DOC.read_text(encoding="utf-8")
    assert "--backend" in text
    assert "fabriek backend list" in text
    assert "fabriek backend inspect" in text
    assert "from fabriek.plugin import" in text
    assert "run_conformance" in text


def test_doc_states_the_trust_boundary_plainly():
    text = DOC.read_text(encoding="utf-8").lower()
    assert "trusted in-process code" in text
    assert "not sandboxed" in text or "does not sandbox" in text
    assert "api_version" in text


def test_docs_site_navigation_and_readme_link_the_page():
    mkdocs = (REPO / "mkdocs.yml").read_text(encoding="utf-8")
    assert "plugin-api.md" in mkdocs
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "plugin-api" in readme


def test_remote_backend_guide_lists_what_a_plugin_must_provide():
    text = DOC.read_text(encoding="utf-8")
    for responsibility in (
        "pod or Job creation",
        "workspace upload",
        "remote durable status",
    ):
        assert responsibility in text
    assert "Do not copy your own process\nenvironment into it" in text


def test_doc_says_the_local_backend_has_no_sandbox():
    text = DOC.read_text(encoding="utf-8")
    assert "It has no sandbox" in text


def test_doc_links_the_bundled_local_plugin_as_the_example():
    text = DOC.read_text(encoding="utf-8")
    assert "src/fabriek/plugins/local/" in text
    assert "Minimal working example" in text


def test_doc_describes_the_pre_host_action_export_lifecycle():
    text = DOC.read_text(encoding="utf-8")
    lower = text.lower()
    flat = " ".join(lower.split())
    assert "export and close happen once at run finalization" not in lower
    assert "calls `export` once at run finalization" not in lower
    assert "delete the resources in `close`" not in lower
    assert "cleanup through cancel and close" not in lower
    assert "not per step" in lower
    assert "before a host-side built-in" in lower
    assert "may be called more than once" in lower
    assert "idempotent" in lower
    assert "close` is called exactly once" in lower
    assert "must not delete its only workspace copy" in lower
    assert "no export has completed successfully" in flat
    assert "capability is absent" in flat
    assert "`prepare` fails" in flat
    assert "export is never called" in flat
    assert "failed export raises `backendexecutionerror`" in flat
    assert "completed with no changes" in flat
    assert "partial local mirror" in lower
    assert "exportreport(exported=false)" in lower
    assert "compatibility note" in lower
    assert "host-side workspace action requires `workspace_export`" in lower
    assert "backendcapabilityerror" in lower


def test_doc_documents_the_workspace_policy_metadata():
    text = DOC.read_text(encoding="utf-8").lower()
    flat = " ".join(text.split())
    assert "workspace_policy" in text
    assert "schema" in text
    assert "format `1`" in text
    assert "literal component-prefix" in text
    assert "fnmatch" in text
    assert "exempt from the inside-workspace rule" in flat
    assert "never seeded" in flat
    assert "created during the run" in flat
    assert "run_conformance` does not send" in flat


def test_doc_defines_run_id_as_the_stable_run_identity():
    text = DOC.read_text(encoding="utf-8")
    lower = text.lower()
    flat = " ".join(lower.split())
    assert "a provider opens one run-scoped session" not in lower
    assert "stable identity of the run" in flat
    assert "checkpoint thread id" in flat
    assert "reuses it unchanged on `--resume`" in flat
    assert "per-open" in flat
    assert "never delete a resource" in flat
    assert "`conformance`" in text
    assert "sessions are never shared across runs or fanout entries" in flat


def test_doc_removes_the_provision_lifecycle_method_and_names_major_2():
    text = DOC.read_text(encoding="utf-8")
    assert "provision" not in text.lower()
    assert "major version is 2" in text.lower()
