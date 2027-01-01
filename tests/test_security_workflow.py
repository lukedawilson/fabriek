"""Regression tests for the CI security scanning workflow.

The workflow is the security gate for this repo. These tests pin the
properties that make it effective: every check class runs, every remote
action is commit-pinned, the dependency scan fails the job on high
severity, the SBOM is uploaded, and suppression stays possible.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "security.yml"

SHA_PIN = re.compile(r"^[^@]+@[0-9a-f]{40}$")


def load_workflow() -> dict:
    assert WORKFLOW.is_file(), f"missing workflow: {WORKFLOW}"
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert isinstance(data, dict), "workflow must be a mapping"
    return data


def triggers(workflow: dict) -> dict:
    value = workflow.get("on")
    if value is None:
        # PyYAML resolves the unquoted key `on` to boolean True (YAML 1.1).
        value = workflow.get(True)
    assert isinstance(value, dict), "workflow must declare a trigger mapping"
    return value


def jobs(workflow: dict) -> dict:
    value = workflow.get("jobs")
    assert isinstance(value, dict), "workflow must declare jobs"
    return value


def steps(job: dict) -> list[dict]:
    value = job.get("steps")
    assert isinstance(value, list) and value, "job must declare steps"
    return value


def step_by_uses(job: dict, prefix: str) -> dict:
    matches = [s for s in steps(job) if str(s.get("uses", "")).startswith(prefix)]
    assert len(matches) == 1, f"expected one {prefix} step, found {len(matches)}"
    return matches[0]


def with_inputs(step: dict) -> dict:
    value = step.get("with")
    assert isinstance(value, dict), "step must declare with inputs"
    return value


def step_inputs(step: dict) -> dict:
    value = step.get("with") or {}
    assert isinstance(value, dict), "with must be a mapping when present"
    return value


def as_text(value: object) -> str:
    return str(value).strip().lower()


def test_workflow_covers_every_required_check_class() -> None:
    workflow = load_workflow()
    assert workflow.get("name") == "Security"
    declared = set(triggers(workflow))
    assert {"push", "pull_request", "schedule", "workflow_dispatch"} <= declared
    assert {"trivy-fs", "trivy-image", "codeql", "gitleaks", "zizmor"} <= set(jobs(workflow))


def test_docs_only_changes_do_not_trigger_scans() -> None:
    workflow = load_workflow()
    declared = triggers(workflow)
    docs_paths = {
        "**/*.md",
        "docs/**",
        "planning-docs/**",
        "aidlc-docs/**",
        "brainstorming/**",
    }
    code_paths = {
        "src/**",
        "tests/**",
        ".github/workflows/**",
        "Dockerfile*",
        "pyproject.toml",
        "uv.lock",
    }
    for event in ("push", "pull_request"):
        event_config = declared[event]
        assert isinstance(event_config, dict), f"{event} must be a mapping"
        ignored = set(event_config.get("paths-ignore") or [])
        assert docs_paths <= ignored, f"{event} must ignore docs-only changes"
        assert not (code_paths & ignored), f"{event} must not ignore code paths"
        assert "paths" not in event_config, f"{event} must use paths-ignore, not an allowlist"


def test_top_level_permissions_are_empty() -> None:
    workflow = load_workflow()
    assert workflow.get("permissions") == {}, "top-level permissions must be empty; each job opts in"


def test_every_remote_action_is_commit_pinned() -> None:
    workflow = load_workflow()
    for job_name, job in jobs(workflow).items():
        for step in steps(job):
            uses = step.get("uses")
            if not uses:
                continue
            uses = str(uses)
            if uses.startswith("./") or uses.startswith("docker://"):
                continue
            assert SHA_PIN.match(uses), f"{job_name}: action not pinned to a commit SHA: {uses}"


def test_no_latest_versions() -> None:
    workflow = load_workflow()
    for job_name, job in jobs(workflow).items():
        for step in steps(job):
            inputs = step.get("with") or {}
            assert isinstance(inputs, dict)
            for key, value in inputs.items():
                if key == "version":
                    assert as_text(value) != "latest", f"{job_name}: version must be pinned, not latest"
            uses = str(step.get("uses", ""))
            assert "@latest" not in uses, f"{job_name}: action uses latest tag: {uses}"


def test_filesystem_scan_covers_vulnerabilities_misconfig_and_secrets() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["trivy-fs"]
    scan_steps = [
        s
        for s in steps(job)
        if as_text(step_inputs(s).get("scan-type")) == "fs"
        and "misconfig" in as_text(step_inputs(s).get("scanners"))
    ]
    assert len(scan_steps) == 1, "expected exactly one Trivy filesystem scan"
    inputs = with_inputs(scan_steps[0])
    scanners = {part.strip() for part in as_text(inputs.get("scanners")).split(",")}
    assert {"vuln", "misconfig", "secret"} <= scanners
    assert as_text(inputs.get("severity")) == "high,critical"
    assert as_text(inputs.get("exit-code")) == "1"
    assert as_text(inputs.get("ignore-unfixed")) == "true"
    assert as_text(inputs.get("version")) == "v0.77.0"


def test_trivy_telemetry_is_disabled() -> None:
    workflow = load_workflow()
    env = workflow.get("env")
    assert isinstance(env, dict), "workflow must declare a top-level env"
    assert as_text(env.get("TRIVY_DISABLE_TELEMETRY")) == "true"


def test_sbom_is_cyclonedx_and_uploaded() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["trivy-fs"]
    sbom_steps = [s for s in steps(job) if as_text(step_inputs(s).get("format")) == "cyclonedx"]
    assert len(sbom_steps) == 1, "expected exactly one CycloneDX SBOM step"
    inputs = with_inputs(sbom_steps[0])
    assert as_text(inputs.get("output")) == "fabriek.cdx.json"
    assert as_text(inputs.get("exit-code")) == "0"
    assert as_text(sbom_steps[0].get("if")) == "always()", (
        "the SBOM must still be generated when the scan gate fails"
    )

    uploads = [s for s in steps(job) if "upload-artifact" in str(s.get("uses", ""))]
    assert len(uploads) == 1, "expected one SBOM upload step"
    upload_inputs = with_inputs(uploads[0])
    assert as_text(upload_inputs.get("name")) == "fabriek-sbom"
    assert as_text(upload_inputs.get("path")) == "fabriek.cdx.json"
    assert as_text(upload_inputs.get("if-no-files-found")) == "error"
    assert as_text(uploads[0].get("if")) == "always()", (
        "the SBOM artifact must still upload when the scan gate fails"
    )


def test_container_scan_builds_every_dockerfile() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["trivy-image"]
    strategy = job.get("strategy", {})
    assert strategy.get("fail-fast") is False
    matrix = strategy.get("matrix", {})
    include = matrix.get("include")
    assert isinstance(include, list) and len(include) == 5
    dockerfiles = {entry.get("dockerfile") for entry in include}
    assert dockerfiles == {
        "Dockerfile",
        "Dockerfile.dotnet",
        "Dockerfile.dotnet-browser",
        "Dockerfile.rust",
        "Dockerfile.worker",
    }
    scans = [s for s in steps(job) if as_text(step_inputs(s).get("scan-type")) == "image"]
    assert len(scans) == 1
    assert as_text(with_inputs(scans[0]).get("exit-code")) == "1"


def test_trivy_image_passes_fabriek_version_to_worker_build() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["trivy-image"]
    resolve = next(s for s in steps(job)
                   if s.get("name") == "Resolve the published Fabriek version")
    assert resolve["if"] == "matrix.name == 'worker'"
    assert "pypi.org/pypi/fabriek/json" in resolve["run"]
    build = next(s for s in steps(job) if s.get("name") == "Build image")
    assert "FABRIEK_VERSION" in build["run"]
    assert "--build-arg" in build["run"]


def test_codeql_scans_python_with_security_extended() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["codeql"]
    init = step_by_uses(job, "github/codeql-action/init@")
    inputs = with_inputs(init)
    assert as_text(inputs.get("languages")) == "python"
    assert as_text(inputs.get("config-file")) == "./.github/codeql/codeql-config.yml"
    root = Path(__file__).resolve().parents[1]
    config_path = root / ".github" / "codeql" / "codeql-config.yml"
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    uses = [as_text(item.get("uses")) for item in config["queries"]]
    assert uses == ["security-extended", "./security/codeql/host-boundary.qls"]


def test_gitleaks_scans_event_range_with_pinned_version() -> None:
    """Push and pull request runs scan the event's commit range; the weekly
    schedule and workflow_dispatch runs scan all history (no log range)."""
    workflow = load_workflow()
    job = jobs(workflow)["gitleaks"]
    permissions = job.get("permissions")
    assert isinstance(permissions, dict), "gitleaks must declare job permissions"
    assert as_text(permissions.get("contents")) == "read"
    assert as_text(permissions.get("pull-requests")) == "read", (
        "the action lists pull request commits even when comments are disabled"
    )
    action = step_by_uses(job, "gitleaks/gitleaks-action@")
    env = action.get("env")
    assert isinstance(env, dict), "gitleaks step must declare env"
    assert re.fullmatch(r"\d+\.\d+\.\d+", as_text(env.get("GITLEAKS_VERSION")))
    checkout = step_by_uses(job, "actions/checkout@")
    assert with_inputs(checkout).get("fetch-depth") == 0
    assert as_text(with_inputs(checkout).get("persist-credentials")) == "false"


def test_zizmor_fails_on_medium_findings() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["zizmor"]
    action = step_by_uses(job, "zizmorcore/zizmor-action@")
    inputs = with_inputs(action)
    assert as_text(inputs.get("advanced-security")) == "false"
    assert as_text(inputs.get("annotations")) == "true"
    assert as_text(inputs.get("min-severity")) == "medium"
    assert as_text(inputs.get("min-confidence")) == "medium"
    assert re.fullmatch(r"v\d+\.\d+\.\d+", as_text(inputs.get("version")))


VERIFIED_PINS = {
    "actions/checkout": "3d3c42e5aac5ba805825da76410c181273ba90b1",
    "actions/upload-artifact": "cf430e030ddbb5b0abf93d22962f4752f3646cd9",
    "aquasecurity/trivy-action": "ed142fd0673e97e23eac54620cfb913e5ce36c25",
    "github/codeql-action/init": "915412ff23e8b7659517e607487dbeae018f2934",
    "github/codeql-action/analyze": "915412ff23e8b7659517e607487dbeae018f2934",
    "gitleaks/gitleaks-action": "e0c47f4f8be36e29cdc102c57e68cb5cbf0e8d1e",
    "zizmorcore/zizmor-action": "1b4550e929643b8b26a62303c6bd64814271a4f1",
}


def test_pins_match_verified_releases() -> None:
    workflow = load_workflow()
    seen = set()
    for job in jobs(workflow).values():
        for step in steps(job):
            uses = step.get("uses")
            if not uses:
                continue
            action, _, sha = uses.partition("@")
            if action in VERIFIED_PINS:
                assert sha == VERIFIED_PINS[action], action
                seen.add(action)
    assert seen == set(VERIFIED_PINS)


def test_uv_lock_is_tracked() -> None:
    root = Path(__file__).resolve().parents[1]
    assert (root / "uv.lock").is_file()
    ignored = [line.strip() for line in
               (root / ".gitignore").read_text().splitlines()]
    assert "uv.lock" not in ignored


def test_trivy_ignores_the_documented_false_positive() -> None:
    root = Path(__file__).resolve().parents[1]
    ignore = (root / ".trivyignore").read_text()
    assert "DS-0002" in ignore
    assert "#" in ignore
    workflow = load_workflow()
    job = jobs(workflow)["trivy-fs"]
    scan = next(step for step in steps(job)
                if step.get("name") == "Scan filesystem")
    assert step_inputs(scan)["trivyignores"] == ".trivyignore"


def test_zizmor_suppressions_are_scoped() -> None:
    root = Path(__file__).resolve().parents[1]
    config = yaml.safe_load((root / "zizmor.yml").read_text())
    assert "ci.yml" in config["rules"]["unpinned-uses"]["ignore"]
    assert "release.yml" in config["rules"]["excessive-permissions"]["ignore"]


def test_dockerfiles_carry_security_patches() -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("Dockerfile", "Dockerfile.dotnet",
                 "Dockerfile.dotnet-browser", "Dockerfile.rust",
                 "Dockerfile.worker"):
        text = (root / name).read_text()
        assert "apt-get upgrade -y" in text, name
    dotnet = (root / "Dockerfile.dotnet").read_text()
    assert "--version 10.0.405" in dotnet
    assert "--version 10.0.404" not in dotnet
    assert "--version 10.0.402" not in dotnet


def test_dotnet_image_drops_the_stale_cryptography_tool_bundle() -> None:
    # SDK 10.0.405 ships DotnetTools/dotnet-user-jwts with a private copy of
    # Microsoft.Bcl.Cryptography 10.0.2, which carries CVE-2026-128145 (fixed
    # in 10.0.16). No fabriek pipeline runs the tool, so the bundle is removed
    # from the image rather than suppressed in .trivyignore.
    root = Path(__file__).resolve().parents[1]
    dotnet = (root / "Dockerfile.dotnet").read_text()
    assert "CVE-2026-128145" in dotnet
    assert "DotnetTools/dotnet-user-jwts" in dotnet


def test_browser_image_builds_the_local_dotnet_base() -> None:
    workflow = load_workflow()
    job = jobs(workflow)["trivy-image"]
    builds = [step for step in steps(job)
              if step.get("name") == "Build the .NET base for the browser image"]
    assert len(builds) == 1
    assert "Dockerfile.dotnet" in builds[0]["run"]
