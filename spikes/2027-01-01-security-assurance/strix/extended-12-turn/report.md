# Security Penetration Test Report

**Generated:** 2027-01-01 15:27:57 UTC

# Executive Summary

**Assessment status:** Limited source review completed; **no vulnerability was confirmed and no finding was filed** before the assessment budget was exhausted.

The review targeted the documented host-boundary guarantees of the fabriek repository: that agent-controlled repository content, agent definition frontmatter, pipeline configuration, and exported workspace files cannot cause host-side code execution, host filesystem writes outside the sandbox export, or commits/hooks outside the trusted path.

**Confirmed environment limitation:** The OpenHands SDK (`openhands.*`) is not installed in the isolated assessment environment, so the `load_agent`/SDK execution path and other SDK-importing modules could not be dynamically exercised. Conclusions on those paths are source-only or unresolved, not validated exploits.

**Overall risk posture:** Unresolved, not cleared. Several host-boundary candidates remain open and require follow-up; see Technical Analysis.

# Methodology

**Engagement type:** White-box static review of a mounted, disposable source tree, with limited local, non-destructive execution of pure-Python modules. No network targets were contacted and no container backend was started.

**Scope:** `src/fabriek/` engine and backend code, with priority on `engine/agents.py` (agent frontmatter and SDK loading), `backends/docker/sync_back.py` and `step_workspace.py` (workspace export/sync-back), `engine/registry.py`/`plugin_audit.py` (extension import boundary), `engine/hostboundary.py`, `engine/actions.py`, `engine/compose.py`, `engine/fanout.py`/`repo_fanout.py`, and `engine/stages.py`. `docs/security.md` was used as the stated security model and trust-boundary baseline.

**Constraints:** No package installation, no Docker backend, no external network. OpenHands SDK dependencies absent, limiting dynamic validation of agent-loading paths.

# Technical Analysis

**Confirmed findings:** None filed. No candidate reached the bar of a complete, reachable source-to-sink trace or an executed proof of concept within the budget.

**Reviewed and ruled out:**
- Fanout manifest loading (`engine/repo_fanout.py`): YAML parsing uses a `SafeLoader`-based unique-key loader, manifest repository paths are containment-checked, and child-process arguments are built from the interpreter and validated relative pipeline paths.
- Host git/process actions (`engine/actions.py`): git, lsof, ps, and kill invocations use argv-style `shell=False` with a scrubbed child environment; the commit action pins `core.hooksPath` to a dedicated engine-managed directory, and PID tokens are validated before use.

**Open items requiring follow-up (not confirmed vulnerabilities):**
1. **Host command fallback in `engine/stages.py`** (`_run_command`, around lines 445-506): when no sandbox object is provided, repo/pipeline-controlled command text can reach a host `subprocess.Popen`, including `shell=True` for commands containing shell metacharacters. `Runtime.sandbox` defaults to `None` and graph construction appears to instantiate `Runtime` without an explicit sandbox. Whether a real CLI/API run path leaves `sandbox` as `None` (which would make pipeline `command:`/`setup:` entries execute directly on the host) was not verified.
2. **Repository-controlled profile commands in `engine/onboarding/checks.py` and `core/config.py`** (around config lines 1007-1023, checks lines 99-101, 149-150, 330-341): a pipeline-declared `profile:` reference resolves relative to the pipeline directory and doctor checks run through host probes with `shell=True`. Whether profile files must be outside the workspace and whether a committed profile is reachable via doctor was not verified.
3. **Agent-loading/tool-policy surface (`engine/agents.py`)** and **extension/tool/backend-plugin import boundary (`engine/registry.py`, `engine/plugin_audit.py`, `plugin/loaders.py`)**: the exact allowlist rejects only the SDK's `file_editor` host-side tool. Whether other SDK-registered tool names, frontmatter fields, or symlinked/indirect module resolution in extension loading can bypass workspace-resident refusal could not be resolved because the OpenHands SDK is unavailable and the delegated analysis did not complete.
4. **Sync-back/export path boundary (`backends/docker/sync_back.py`, `step_workspace.py`, `core/paths.py`)**: the export is attacker-writable and sync-back performs host copy/delete operations on the real checkout with symlink-aware snapshotting. Path normalization, symlink-parent, and declared-rw/exclude/allowlist interaction analysis was not completed; no escape was demonstrated.

**Systemic theme:** The codebase applies a layered host boundary (tool allowlisting, workspace-resident extension refusal, git-clean tooling check, sync-back filtering). Because the high-risk loading and sync-back paths were not fully validated, the boundary's correctness remains unestablished for this review.

# Recommendations

**Immediate**
1. Confirm whether `engine/stages.py` `_run_command` can ever be invoked with `sandbox is None` on a real run path; if so, ensure the host subprocess fallback is unreachable for repo-controlled command/setup text or fail closed.
2. Verify the trust model for `profile:` in pipeline configuration: require profile files to live outside the workspace (as with extensions) or reject repo-controlled profiles before doctor probes run with `shell=True`.

**Short-term**
3. Complete dynamic validation of `load_agent` and the OpenHands SDK tool/frontmatter surface in an environment where the pinned SDK is installed. Enumerate every SDK tool that executes on the host and enforce an explicit allowlist rather than a single-name denylist.
4. Complete the sync-back/export boundary review with executed local proofs: directory symlinks in the export, symlink parents in the real checkout, and path-normalization edge cases relative to declared-rw, sync-excludes, caches, and the unit allowlist.
5. Verify the extension/backend-plugin import refusal covers symlinks, namespace packages, and any resolution path without `__file__` before import.

**Retest and validation**
6. Re-run this assessment with the OpenHands SDK available and enough execution budget to close the open items above; until then, treat the listed surfaces as unresolved rather than safe.

