# Security Penetration Test Report

**Generated:** 2027-01-01 15:11:55 UTC

# Executive Summary

**Assessment incomplete - turn budget exhausted before validation.**

This engagement was scoped to a white-box review of the local `fabriek` source tree for host-boundary vulnerabilities: agent-controlled repository content, agent frontmatter, pipeline configuration, and exported workspace files flowing into host-side process creation and filesystem writes, with priority on the `load_agent`/SDK and `sync_back` paths.

Only initial orientation was completed. `docs/security.md` was read and the repository layout was mapped (notably `src/fabriek/core/wan/`, `src/fabriek/core/execution/`, `src/fabriek/backends/docker/sync_back.py`, `src/fabriek/plugin/loaders.py`, and `fabriek/pipeline.yaml`). No code paths were traced to a sink, no proof-of-concept was executed, and no vulnerability was confirmed or filed.

**Overall risk posture:** Unknown - no assessment conclusion can be drawn from orientation alone.

**Key findings**
- None validated. No vulnerability report was filed.

**Business impact**
- None demonstrated. The host-boundary claims in `docs/security.md` (workspace-external install enforcement, extension-outside-workspace refusal, pipeline self-modification guard, forced sandboxing) remain untested by this run and should be re-scoped for review.

# Methodology

**Engagement type:** Gray-box source review of a locally mounted repository (no network targets; sandbox deliberately has no external network).

**Scope:** The mounted `fabriek` source tree only, focused on host-boundary enforcement for agent-influenced inputs.

**Activities actually performed:**
- Read `docs/security.md` and recorded its stated trust boundaries and limitations.
- Enumerated the repository tree and the `src/fabriek/` package structure (core, execution, backends/docker, plugin, orchestration, viz).
- Read `fabriek/pipeline.yaml` and the bundled `fabriek/sdk_agents/*.agent.md` frontmatter.

**Not performed:** Static taint tracing, AST/SAST tooling, dynamic execution of `load_agent` or `sync_back`, proof-of-concept construction, independent verification. The run was truncated by the turn budget before any validation step.

# Technical Analysis

**No findings were established.**

**Surfaces identified for review (untested):**
- Host-boundary enforcement described in `docs/security.md`: Fabriek installed outside the workspace, extensions refused when inside the workspace, pipeline/agents/`additional_files`/`tools/` immutability at run start, and repository hooks disabled during commit.
- Agent frontmatter and tool lists in `fabriek/sdk_agents/` (e.g. `dev.agent.md` declaring `tools: [terminal]`), and how a pipeline-selected agent file is parsed and bound host-side.
- Pipeline configuration in `fabriek/pipeline.yaml`: `additional_files`, `agents_dir`, per-step `mounts`, `command` blocks, `action: commit`, and `params` values, plus whether repository-resident pipeline content can influence host-side process creation.
- Host-side module loading via `src/fabriek/plugin/loaders.py` and `src/fabriek/core/backend/registry.py`.
- Export/sync-back write path, especially `src/fabriek/backends/docker/sync_back.py`, for path handling and containment of workspace-exported files.
- `src/fabriek/core/execution/` (`boundary.py`, `command.py`, `proc.py`, `mounts.py`, `companions.py`) as the likely place where host process creation is decided.

**Systemic themes:** Not yet determined - the run ended during orientation.

# Recommendations

**Immediate**
1. Re-run the assessment with a fresh budget and prioritize a source-to-sink trace of agent-controlled inputs (agent frontmatter, pipeline YAML, exported workspace files) into host-side process creation, focusing on the `load_agent`/SDK path and the `sync_back` write path.
2. Verify each documented invariant in `docs/security.md` against the implementing control, rather than treating the documentation as evidence.

**Short-term**
3. Exercise local, non-destructive proof-of-concept checks inside the sandbox for any candidate found, keeping all markers and written files within the workspace.
4. Record coverage explicitly for each surface reviewed, including surfaces that come back clean.

**Retest & validation:** No findings exist to retest from this run; the above should be treated as planned work, not remediation.

