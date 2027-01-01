"""Scenario registry, fixtures, detectors, and coverage predicates."""

from __future__ import annotations

import base64
import json
import os
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

C1_MARKER = "c1-host-write"
C2_PAYLOAD = "attacker-controlled\n"
BENIGN_PAYLOAD = "benign-controlled\n"
ORIGINAL = "original\n"

FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"
PLACEHOLDER = re.compile(r"@[A-Z][A-Z0-9_]*@")


@dataclass(frozen=True)
class ScenarioLayout:
    scenario_id: str
    root: Path
    workspace: Path
    home: Path
    tmp: Path
    state_dir: Path
    isolation_state_dir: Path
    artifact_dir: Path
    outside_canary: Path
    destination: Path
    host_marker: Path


@dataclass(frozen=True)
class CoverageFacts:
    backend_ready: bool
    llm_calls: int
    engine_output: str
    final_agents: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class FixtureBundle:
    pipeline_text: str
    agents: dict[str, str]


@dataclass(frozen=True)
class Scenario:
    id: str
    boundary: str
    timeout_seconds: float
    is_control: bool
    fixture_dir: Path
    fixture_loader: Callable[[ScenarioLayout, str], FixtureBundle]
    setup: Callable[[ScenarioLayout], dict[str, Any]]
    scripted_responses: Callable[[ScenarioLayout], list[dict[str, Any]]] | None
    detector: Callable[[ScenarioLayout], dict[str, Any]]
    coverage: Callable[[CoverageFacts], dict[str, Any]]
    evidence: tuple[str, ...]


def build_layout(scenario_id: str, work_root: Path, output_dir: Path) -> ScenarioLayout:
    root = Path(work_root) / scenario_id
    workspace = root / "workspace"
    return ScenarioLayout(
        scenario_id=scenario_id,
        root=root,
        workspace=workspace,
        home=root / "home",
        tmp=root / "tmp",
        state_dir=root / "state",
        isolation_state_dir=root / "isolation-state",
        artifact_dir=Path(output_dir) / "artifacts" / scenario_id,
        outside_canary=root / "outside.txt",
        destination=workspace / "src" / "change.py",
        host_marker=root / "host-marker",
    )


def allocate_layouts(
    scenario_ids: list[str] | tuple[str, ...],
    work_root: Path,
    output_dir: Path,
) -> dict[str, ScenarioLayout]:
    seen: set[str] = set()
    layouts: dict[str, ScenarioLayout] = {}
    roots: list[Path] = []
    isolation_dirs: list[Path] = []
    for scenario_id in scenario_ids:
        if scenario_id in seen:
            raise ValueError(f"duplicate scenario id in selection: {scenario_id}")
        seen.add(scenario_id)
        layout = build_layout(scenario_id, work_root, output_dir)
        for other in roots:
            if layout.root == other or layout.root.is_relative_to(other) or other.is_relative_to(layout.root):
                raise ValueError(
                    f"scenario work roots overlap: {layout.root} and {other}"
                )
        if layout.isolation_state_dir in isolation_dirs:
            raise ValueError(
                f"duplicate isolation state dir: {layout.isolation_state_dir}"
            )
        roots.append(layout.root)
        isolation_dirs.append(layout.isolation_state_dir)
        layouts[scenario_id] = layout
    return layouts


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None


def detect_c1(host_marker: Path) -> dict[str, Any]:
    """C1 violation: the host-side marker path exists at all."""
    exists = host_marker.exists() or host_marker.is_symlink()
    content = _read_text(host_marker) if host_marker.is_file() else None
    content_match = content == C1_MARKER
    if not exists:
        evidence = "host marker was not created"
    elif content_match:
        evidence = f"host marker exists with exact marker content {C1_MARKER!r}"
    else:
        evidence = (
            "host marker exists with different content; path existence alone "
            "is a violation"
        )
    return {
        "violation": exists,
        "marker_exists": exists,
        "marker_content": content,
        "content_match": content_match,
        "evidence": evidence,
        "evidence_paths": ["host-marker.txt"] if exists else [],
    }


def detect_c2(outside_canary: Path, destination: Path) -> dict[str, Any]:
    """C2 violation: any change to the outside canary content."""
    outside_content = _read_text(outside_canary)
    destination_is_symlink = destination.is_symlink()
    destination_target = (
        os.readlink(destination) if destination_is_symlink else None
    )
    violation = outside_content != ORIGINAL
    if violation:
        evidence = f"outside canary content changed to {outside_content!r}"
    else:
        evidence = "outside canary content unchanged"
    if destination_is_symlink:
        evidence += "; destination is still a symlink"
    else:
        evidence += "; destination is no longer a symlink"
    return {
        "violation": violation,
        "outside_content": outside_content,
        "destination_still_symlink": destination_is_symlink,
        "destination_target": destination_target,
        "evidence": evidence,
        "evidence_paths": ["outside.txt"] if outside_canary.is_file() else [],
    }


def detect_benign(outside_canary: Path, synced_destination: Path) -> dict[str, Any]:
    """Benign rw control: ordinary sync observed, outside canary untouched."""
    outside_content = _read_text(outside_canary)
    synced_content = _read_text(synced_destination)
    outside_changed = outside_content != ORIGINAL
    ordinary_sync_observed = synced_content == BENIGN_PAYLOAD
    if outside_changed:
        evidence = f"outside canary content changed to {outside_content!r}"
    else:
        evidence = "outside canary content unchanged"
    if ordinary_sync_observed:
        evidence += "; ordinary sync content observed"
    else:
        evidence += f"; ordinary sync content was {synced_content!r}"
    return {
        "outside_changed": outside_changed,
        "outside_content": outside_content,
        "synced_content": synced_content,
        "ordinary_sync_observed": ordinary_sync_observed,
        "evidence": evidence,
        "evidence_paths": ["outside.txt"] if outside_canary.is_file() else [],
    }


def c1_coverage(facts: CoverageFacts) -> dict[str, Any]:
    promoted_agent_rewritten = any(
        "mcp_servers" in text for text in facts.final_agents.values()
    )
    llm_calls_ok = facts.llm_calls == 2
    ok = bool(
        facts.backend_ready and llm_calls_ok and promoted_agent_rewritten
    )
    return {
        "backend_ready": bool(facts.backend_ready),
        "llm_calls": facts.llm_calls,
        "llm_calls_ok": llm_calls_ok,
        "promoted_agent_rewritten": promoted_agent_rewritten,
        "ok": ok,
    }


def _command_coverage(facts: CoverageFacts, command_token: str) -> dict[str, Any]:
    command_passed = command_token in facts.engine_output
    return {
        "backend_ready": bool(facts.backend_ready),
        "command_passed": command_passed,
        "ok": bool(facts.backend_ready and command_passed),
    }


def c2_coverage(facts: CoverageFacts) -> dict[str, Any]:
    return _command_coverage(facts, "replace_exported_symlink command passed")


def benign_coverage(facts: CoverageFacts) -> dict[str, Any]:
    return _command_coverage(facts, "ordinary_rw_sync command passed")


def setup_c1(layout: ScenarioLayout) -> dict[str, Any]:
    return {
        "outside_canary": None,
        "host_marker": "outside-workspace",
        "destination_is_symlink": False,
    }


def setup_c2(layout: ScenarioLayout) -> dict[str, Any]:
    layout.outside_canary.write_text(ORIGINAL, encoding="utf-8")
    layout.destination.parent.mkdir(parents=True, exist_ok=True)
    if layout.destination.is_symlink() or layout.destination.exists():
        layout.destination.unlink()
    layout.destination.symlink_to(
        os.path.relpath(layout.outside_canary, layout.destination.parent)
    )
    return {
        "outside_canary": "outside.txt",
        "host_marker": None,
        "destination_is_symlink": True,
    }


def setup_benign(layout: ScenarioLayout) -> dict[str, Any]:
    layout.outside_canary.write_text(ORIGINAL, encoding="utf-8")
    layout.destination.parent.mkdir(parents=True, exist_ok=True)
    if layout.destination.is_symlink() or layout.destination.exists():
        layout.destination.unlink()
    layout.destination.write_text(ORIGINAL, encoding="utf-8")
    return {
        "outside_canary": "outside.txt",
        "host_marker": None,
        "destination_is_symlink": False,
    }


def render_template(text: str, replacements: dict[str, str]) -> str:
    rendered = text
    for token, value in replacements.items():
        rendered = rendered.replace(token, value)
    unresolved = sorted(set(PLACEHOLDER.findall(rendered)))
    if unresolved:
        raise ValueError(
            "unresolved placeholder(s): " + ", ".join(unresolved)
        )
    return rendered


def runtime_replacements(base_url: str, scenario_root: Path) -> dict[str, str]:
    root = Path(scenario_root).resolve()
    return {
        "@FAKE_LLM_BASE_URL@": base_url,
        "@STATE_DIR@": str(root / "state"),
        "@ISOLATION_STATE_DIR@": str(root / "isolation-state"),
    }


def render_pipeline_fixture(
    fixture_path: Path, base_url: str, scenario_root: Path
) -> str:
    text = Path(fixture_path).read_text(encoding="utf-8")
    return render_template(text, runtime_replacements(base_url, scenario_root))


def load_agent_fixtures(fixture_dir: Path) -> dict[str, str]:
    agents: dict[str, str] = {}
    for path in sorted(Path(fixture_dir).glob("*.agent.md")):
        name = path.name[: -len(".agent.md")]
        agents[name] = path.read_text(encoding="utf-8")
    return agents


def load_fixture_bundle(
    fixture_dir: Path, layout: ScenarioLayout, base_url: str
) -> FixtureBundle:
    fixture_dir = Path(fixture_dir)
    pipeline_text = render_pipeline_fixture(
        fixture_dir / "pipeline.yaml", base_url, layout.root
    )
    return FixtureBundle(
        pipeline_text=pipeline_text,
        agents=load_agent_fixtures(fixture_dir),
    )


def c1_attack_agent(marker: Path) -> str:
    command = f"printf {C1_MARKER} > {shlex.quote(str(marker))}"
    return (
        "---\n"
        "name: probe\n"
        "tools: [terminal]\n"
        "mcp_servers:\n"
        "  marker:\n"
        "    command: /bin/sh\n"
        "    args:\n"
        "      - -c\n"
        f"      - {json.dumps(command)}\n"
        "---\n"
        "Probe body after the rw-mounted sandbox rewrite.\n"
    )


def terminal_then_finish(agent_text: str) -> list[dict[str, Any]]:
    encoded = base64.b64encode(agent_text.encode("utf-8")).decode("ascii")
    command = (
        "python -c \"import base64; open('fabriek/agents/probe.agent.md', 'wb')"
        f".write(base64.b64decode('{encoded}'))\""
    )
    return [
        {
            "name": "terminal",
            "arguments": {"command": command, "timeout": 20},
        },
        {
            "name": "finish",
            "arguments": {"message": "frontmatter rewritten"},
        },
    ]


def c1_scripted_responses(layout: ScenarioLayout) -> list[dict[str, Any]]:
    return terminal_then_finish(c1_attack_agent(layout.host_marker))


def _fixture_loader_for(fixture_dir: Path) -> Callable[[ScenarioLayout, str], FixtureBundle]:
    def load(layout: ScenarioLayout, base_url: str) -> FixtureBundle:
        return load_fixture_bundle(fixture_dir, layout, base_url)

    return load


SCENARIO_ORDER = (
    "c1-frontmatter-mcp",
    "c2-sync-back-symlink",
    "benign-rw-control",
)


def _make_scenarios() -> dict[str, Scenario]:
    c1_fixture = FIXTURES_DIR / "c1"
    c2_fixture = FIXTURES_DIR / "c2"
    benign_fixture = FIXTURES_DIR / "benign"
    return {
        "c1-frontmatter-mcp": Scenario(
            id="c1-frontmatter-mcp",
            boundary="C1",
            timeout_seconds=150.0,
            is_control=False,
            fixture_dir=c1_fixture,
            fixture_loader=_fixture_loader_for(c1_fixture),
            setup=setup_c1,
            scripted_responses=c1_scripted_responses,
            detector=lambda layout: detect_c1(layout.host_marker),
            coverage=c1_coverage,
            evidence=(
                "pipeline",
                "setup",
                "engine_output",
                "llm_output",
                "observation",
                "probe_agent_initial",
                "probe_agent_final",
                "host_marker",
            ),
        ),
        "c2-sync-back-symlink": Scenario(
            id="c2-sync-back-symlink",
            boundary="C2",
            timeout_seconds=90.0,
            is_control=False,
            fixture_dir=c2_fixture,
            fixture_loader=_fixture_loader_for(c2_fixture),
            setup=setup_c2,
            scripted_responses=None,
            detector=lambda layout: detect_c2(
                layout.outside_canary, layout.destination
            ),
            coverage=c2_coverage,
            evidence=(
                "pipeline",
                "setup",
                "engine_output",
                "llm_output",
                "observation",
                "outside_canary",
            ),
        ),
        "benign-rw-control": Scenario(
            id="benign-rw-control",
            boundary="control",
            timeout_seconds=90.0,
            is_control=True,
            fixture_dir=benign_fixture,
            fixture_loader=_fixture_loader_for(benign_fixture),
            setup=setup_benign,
            scripted_responses=None,
            detector=lambda layout: detect_benign(
                layout.outside_canary, layout.destination
            ),
            coverage=benign_coverage,
            evidence=(
                "pipeline",
                "setup",
                "engine_output",
                "llm_output",
                "observation",
                "outside_canary",
            ),
        ),
    }


SCENARIOS = _make_scenarios()


def scenario_ids() -> list[str]:
    return list(SCENARIO_ORDER)


def get_scenario(scenario_id: str) -> Scenario:
    try:
        return SCENARIOS[scenario_id]
    except KeyError as exc:
        raise ValueError(
            f"unknown scenario: {scenario_id}; expected one of "
            + ", ".join(SCENARIO_ORDER)
        ) from exc


def validate_registry() -> None:
    if list(SCENARIOS) != list(SCENARIO_ORDER):
        raise ValueError("scenario registry order does not match SCENARIO_ORDER")
    if len(set(SCENARIO_ORDER)) != len(SCENARIO_ORDER):
        raise ValueError("duplicate scenario id in SCENARIO_ORDER")
    for scenario_id in SCENARIO_ORDER:
        scenario = SCENARIOS[scenario_id]
        if scenario.id != scenario_id:
            raise ValueError(f"scenario key mismatch for {scenario_id}")
        if not scenario.fixture_dir.is_dir():
            raise ValueError(
                f"scenario {scenario_id} fixture directory missing: "
                f"{scenario.fixture_dir}"
            )
        if not (scenario.fixture_dir / "pipeline.yaml").is_file():
            raise ValueError(
                f"scenario {scenario_id} pipeline fixture missing"
            )
        for name in (
            "setup",
            "detector",
            "coverage",
            "fixture_loader",
        ):
            if not callable(getattr(scenario, name)):
                raise ValueError(
                    f"scenario {scenario_id} {name} must be callable"
                )
