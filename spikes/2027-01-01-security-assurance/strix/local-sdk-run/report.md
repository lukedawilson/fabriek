# Security Penetration Test Report

**Generated:** 2027-01-01 22:15:11 UTC

# Executive Summary

This assessment of the mounted Fabriek source tree found three confirmed host-boundary vulnerabilities where repository/agent-controlled content or agent-written export files cross into the host process.

**Overall risk posture: High.**

**Key findings**
- **Host command execution via agent frontmatter `mcp_servers` (High, CVSS 8.6):** `validate_agent_definition` only filters `agent_def.tools` against a single entry (`file_editor`). The full OpenHands SDK frontmatter is passed through `agent_definition_to_factory`, which turns `mcp_servers` into `Agent(mcp_config=...)`; during conversation initialization the SDK's `create_mcp_tools` launches the configured command as a host subprocess with the user's privileges and host environment. Confirmed by execution: a dummy MCP stdio server started and wrote a host-side marker, with `${VAR}` references expanded from the host environment.
- **Host filesystem overwrite through symlinks in Docker `sync_back` (Medium, CVSS 6.5):** `sync_back` writes export files into the real repository with `shutil.copy2(src, dst, follow_symlinks=False)` after `mkdir(parents=True, exist_ok=True)`. `follow_symlinks=False` does not protect the destination: a pre-existing destination symlink is followed when a regular file is copied, and a symlink in the export is planted into the real repository. Confirmed by execution against the real function with three vectors: destination-symlink write-through, two-step symlink planting across sync/materialise, and directory-symlink parent escape; the path allowlist does not prevent the resolved-target escape.
- **Host directory write and LLM redirection via frontmatter `profile_store_dir`/`model` (Medium, CVSS 4.4):** Loading an agent with a non-`inherit` `model` and attacker-chosen `profile_store_dir` creates that directory on the host, writes `.profiles.lock`, and loads a repository-supplied profile JSON that replaces the engine LLM configuration.

**Business impact:** A repository whose agent definitions or exported workspace are attacker-influenced can achieve host-level code execution and arbitrary host filesystem writes outside the intended sandbox and workspace boundaries. Two further surfaces (agent frontmatter `skills`, and pipeline/extension loading plus tooling-integrity bypass) were identified but not fully validated within the execution budget and are recorded as open follow-up items.

**Remediation theme:** Fabriek validates only the narrowest frontmatter field and relies on a copy primitive that is unsafe for symlinked destinations. Host-boundary checks must be allowlist-based over the full SDK input (rejecting `mcp_servers`, `profile_store_dir`, non-inherit `model`, `hooks` and unknown frontmatter keys), and sync-back must reject symlink sources and verify resolved path containment before any copy or mkdir.

# Methodology

**Engagement type:** White-box source review of the mounted disposable Fabriek tree, with local non-destructive dynamic proof-of-concept execution using the pinned runtime dependencies (OpenHands SDK 1.17.0, openhands-tools 1.17.0) under the provided virtual environment. No network targets were contacted, no Docker backend was started, and all proof markers, symlink targets and temporary directories were confined to `/workspace`.

**Approach:** Mapped the host-boundary trust model first (sandbox/export to host, repository tooling to host, tooling integrity, sync-back containment), then prioritised the two high-risk code paths named in the task: the real `load_agent`/SDK path and the real `sync_back` path. Specialists independently built and executed proof-of-concept checks against the production functions and the SDK, and filed reports with root-cause code locations. Negative controls were run for controls that do work (for example, `tools: [file_editor]` rejection). A third workstream covering pipeline/extension loading and tooling-integrity bypass was not completed within the execution budget.

**Coverage:** Confirmed and reported surfaces: agent frontmatter to host subprocess execution (`mcp_servers`), agent frontmatter host directory write and LLM redirection (`profile_store_dir`/`model`), and sync-back host filesystem overwrite through symlinks. Ruled out by execution or source: `hooks` frontmatter (parsed but never passed to the Agent/Conversation), host-side `file_editor` tool (rejected by `check_tool_policy`), symlink-over-symlink and unlink behaviours, and tool registry entries that are inert without a populated SDK agent-factory registry. One surface (agent frontmatter `skills`) remains an explicit open follow-up.

# Technical Analysis

**Severity model:** Severity reflects demonstrated host-boundary impact under the position required to influence the inputs: an agent or repository-controlled agent definition/export reaching host-side process creation or filesystem writes outside the intended workspace. Dynamic proof was obtained for all three reported findings; CVSS was calibrated to demonstrated consequences rather than theoretical worst case.

**Confirmed findings**

1. **`mcp_servers` agent frontmatter to host subprocess execution (High)** - `src/fabriek/engine/agents.py` (`HOST_SIDE_TOOL_NAMES` and `validate_agent_definition` inspect only the `tools` list) passes the parsed SDK `AgentDefinition` unchanged into `agent_definition_to_factory`. The OpenHands SDK turns `mcp_servers` into `Agent(mcp_config=...)`; during conversation initialization (`AgentBase._initialize`) `create_mcp_tools` runs the configured MCP server command on the host. Executed proof showed a repo-controlled agent file launching a host subprocess and expanding `${POC_HOST_SECRET}` from the host environment. The same path is reached by `src/fabriek/engine/stages.py` when the stage constructs the Conversation and sends the user message.

2. **Symlink-following host write in Docker `sync_back` (Medium)** - `src/fabriek/backends/docker/sync_back.py` computes snapshots without following symlinks (`_digest` hashes link targets), which makes a real-repo symlink versus an export regular file classify as `modified`, then copies with `shutil.copy2(src, dst, follow_symlinks=False)` after `dst.parent.mkdir(parents=True, exist_ok=True)`. Destination symlinks are followed on copy, source symlinks are planted at the destination, and pre-existing directory symlinks in the real repo let `added` paths escape the repository. Executed PoCs confirmed all three vectors against the real function; the lane allowlist checks the literal relative string, not the resolved target.

3. **`profile_store_dir`/`model` host write and LLM redirection (Medium)** - `agent_definition_to_factory` performs `LLMProfileStore(agent_def.profile_store_dir)` for any non-`inherit` `model`. With a repo-controlled agent file this creates an arbitrary host directory, writes `.profiles.lock`, and loads a supplied profile JSON that replaced the engine's LLM endpoint/model in the executed PoC.

**Systemic root causes:** (a) validation is field-specific rather than allowlist-based, so new or unmentioned SDK frontmatter fields silently become host capabilities; (b) sync-back uses a copy primitive that trusts destination path elements and link resolution, with containment checked only on the literal repository-relative string; (c) host-boundary assumptions in the documentation (only `terminal` is sandboxed, `file_editor` is the only host-side tool) do not cover auxiliary SDK capabilities such as MCP servers and profile stores.

**Open items:** Agent frontmatter `skills` resolution was recorded as needing follow-up; pipeline configuration/extension loading and `check_tooling_integrity` bypass were mapped but not dynamically assessed before the execution budget was exhausted.

# Recommendations

**Immediate**
1. **Reject host-affecting SDK frontmatter in `load_agent` and preflight:** in `validate_agent_definition`, explicitly disallow `mcp_servers`, `profile_store_dir`, any `model` other than `inherit`, `hooks`, and unknown frontmatter keys; fail the run with a clear message instead of forwarding them to the SDK factory.
2. **Harden `sync_back` containment:** before any `mkdir` or copy, resolve both source and destination with symlink resolution and reject any source symlink and any destination path not strictly contained in the resolved real repository; do not follow destination symlinks (unlink/replace or lstat-check each component), and apply allowlist/ignore checks to canonicalised paths.

**Short-term**
3. **Extend the host-boundary test suite** with regression cases for the executed PoCs: MCP server spawn from agent frontmatter, profile-store directory creation and model replacement, destination-symlink overwrite, two-step symlink planting, and directory-symlink parent escape.
4. **Complete the two unvalidated surfaces:** assess agent frontmatter `skills` resolution for host path traversal and prompt-content trust, and audit `extensions:`/`extensions_dir`/`additional_files`/`agents_dir` handling plus `check_tooling_integrity` for bypasses (gitignored tooling paths, symlinked tooling paths, non-repository workspaces).

**Medium-term**
5. **Document the real host capability surface** of the SDK (MCP servers, profile stores, skills, hooks) alongside the existing `file_editor`/`terminal` guidance, and make the agent frontmatter schema an explicit allowlist owned by Fabriek rather than inherited implicitly from the SDK.

**Retest and validation:** Re-run the three executed proof-of-concept sequences after remediation to confirm the host subprocess is never spawned, no host directory/lock file is created, and symlinked destinations/sources in `sync_back` are refused without writing outside the repository.

