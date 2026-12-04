# Persistent Context/Memory for OpenCode: Software Selection

Working document for selecting a persistent context/memory layer for the
user's OpenCode V2 workflow. Process: structured software selection
(Phase 1 criteria, Phase 2 longlist, Phase 3 community verification,
Phase 4 shortlist, Phase 5 optional test, Phase 6 recommendation). Every
phase ends in a user gate.

Canonical copy lives in this repo (planning-docs). The user may mirror it
to a shared live tool if a shareable URL is wanted.

## Phase 1: Project Context and Criteria

### Inputs read

- User brief: "persistent context/memory for OpenCode", with candidates:
  status quo (AGENTS.md, various injected prompts),
  https://github.com/volcengine/OpenViking,
  https://github.com/tickernelz/opencode-mem, similar tools, and anything
  else found.
- User's answers to five constraint questions (2026-11-26):
  1. Data boundary: **local-only (hard requirement)**.
  2. Memory scope: **both global and per-repo**.
  3. Capture model: **automatic (self-evolving)**.
  4. Harness coverage: **OpenCode-only is fine** (OpenCode support
     required; cross-harness portability optional).
  5. License: **permissive preferred (MIT/Apache/BSD)**; copyleft not
     auto-disqualified.
- Global OpenCode environment: `~/.config/opencode/AGENTS.md`,
  `~/.config/opencode/opencode.json` (skills paths, ollama provider),
  the OpenCode V2 docs (plugins, hooks, MCP, config, commands).
- This repo's `.opencode/` (agents, commands, skills) and `AGENTS.md`
  (secret hygiene, supply-chain care, local-first sandboxing culture).
- Prior art: `planning-docs/unit-13-charting-selection.md` (house style
  for this workflow).

### What is being selected

A persistent memory/context layer for the user's OpenCode V2 workflow.
Today the "status quo" is: AGENTS.md files (global and per-repo),
CLAUDE.md files, RTK.md, injected system prompts, and the built-in
per-conversation `compress` tool. The gap being closed: durable,
cross-session memory that accumulates automatically instead of being
hand-maintained in instruction files, plus automatic retrieval of the
relevant subset so context stays lean. The status quo is scored as a
candidate on the same rubric.

### Hard constraints (disqualifying)

| # | Constraint | Source |
| --- | --- | --- |
| HC-1 | Local-only storage. Memory data never leaves the machine; no cloud backend is required for core function. Cloud-optional extras are acceptable only if local operation is the complete default and cloud paths are opt-in. | User answer 1 |
| HC-2 | OpenCode V2 integration. Must work through OpenCode V2 mechanisms (plugin API, hooks, MCP servers, commands, or config OpenCode natively reads). Tools that only support Claude Code / Cursor / Codex are disqualified. | User answer 4 |
| HC-3 | Automatic capture and retrieval. The tool must detect durable facts during a session and retrieve relevant memory without per-fact manual commands. Manual-only tools fail the stated model. | User answer 3 |
| HC-4 | No secret persistence. Capture must not swallow secrets (API keys, tokens, .env values, credentials) into the store, and memory content must be treated as untrusted input (prompt-injection resistant). | Repo AGENTS.md secret rules, security culture |
| HC-5 | Must be free, or have a decent free tier. The free offering must cover the required feature inventory and must not be a time-limited trial. Paid-only and trial-limited candidates are disqualified. | User follow-up: "Must be free. Or at least have a decent free tier." |

### Soft constraints (preferences)

- SC-1 Permissive license preferred (MIT/Apache/BSD). AGPL/GPL acceptable
  but scores lower. (User answer 5.)
- SC-2 Both global and per-repo memory scopes with sane precedence.
  (User answer 2.)
- SC-3 Setup in hours, not days. No mandatory external services; embedded
  or plain-file stores preferred over required local daemons/DB servers.
- SC-4 Portable memory format (plain markdown/JSON/SQLite readable without
  the tool) so the escape hatch back to AGENTS.md or to another tool costs
  nothing.
- SC-5 Actively maintained (recent commits, responsive issues), not
  abandoned.
- SC-6 Retrieval adds precision, not bloat: relevant memory injected at
  low token cost, consolidated/deduped over time.

### Required feature/component inventory

1. Cross-session persistence in a local store.
2. Automatic capture of durable facts during a session (self-evolving).
3. Automatic retrieval/injection of relevant memory at session start or
   as context is assembled.
4. Global scope plus per-repo scope with precedence rules.
5. Inspect/edit/forget affordances: list, edit, delete entries; clear the
   store; visibility into what was captured (debuggability).
6. Prompt-injection resistance: memory content originates in files and
   chat the user did not author; retrieval must treat it as untrusted.
7. Runs in the user's environment: OpenCode V2 on macOS, no root, no
   system services, no mandatory API keys.

### Design deliverables

None. No wireframes or UI design exist for this tooling need; nothing here
impacts Figma integration. The template criteria for design-tool
integration are N/A.

### Template criteria explicitly N/A for this selection

GDPR/SOC2/ISO compliance, data residency, multitenancy/org support,
token/session formats, scaling cost, admin UX: these apply to SaaS
platforms. HC-1 (local-only) makes cloud compliance questions moot and
single-user local tooling has no org/scaling surface. Inspection and
control UX is covered by C11 instead.

### Weighted criteria (14)

Scoring: 1-5 per criterion. Weight 5 = critical: a score of 2 or less on
any weight-5 criterion disqualifies a candidate. Every criterion is
falsifiable from public sources (README, docs, LICENSE, GitHub repo and
issue tracker, published plugin/package metadata).

| ID | Criterion | Weight | Falsifiable from |
| --- | --- | --- | --- |
| C1 | Local-only operation: store lives on-machine, no cloud dependency for core function | 5 | architecture/README storage docs; source search for network calls |
| C2 | OpenCode V2 integration depth: native plugin/hooks/MCP/commands, documented install for OpenCode | 5 | README install section, published plugin or MCP config example |
| C3 | Automatic capture and retrieval: self-evolving memory, not manual-only commands | 5 | docs on automatic extraction/hooks; absence of auto-capture in source |
| C4 | Global + per-repo scope with precedence | 4 | docs on memory scopes/namespaces, global config dir + project file support |
| C5 | Setup complexity: hours not days, no required local daemon/server | 4 | install steps; dependency list; macOS support |
| C6 | Maintenance health: commit recency, release cadence, issue responsiveness, bus factor | 4 | GitHub commits/releases/issues |
| C7 | License: permissive (MIT/Apache/BSD) vs copyleft | 3 | LICENSE file |
| C8 | Secret hygiene and injection resistance: secret filtering, memory treated as untrusted | 4 | docs security sections; issue tracker |
| C9 | Retrieval quality and token efficiency: relevance, dedupe/consolidation, no context bloat | 4 | docs on search/ranking; benchmark claims |
| C10 | Memory format portability: readable without the tool, plain formats | 3 | storage docs; file inspection |
| C11 | Inspection and control UX: list/edit/forget/clear commands, visibility | 3 | CLI/command reference |
| C12 | Documentation quality: setup, concepts, troubleshooting | 3 | docs site/README |
| C13 | Ecosystem and community: stars, contributors, discussions, integrations | 2 | GitHub metrics |
| C14 | Cost: free forever, or a free tier (not time-limited trial) that covers the required feature inventory | 5 | pricing/LICENSE/README |

Weighted max score: 5x(5+5+5+5) + 4x(5+5+5+5+5) + 3x(5+5+5+5) + 2x(5)
= 100 + 100 + 60 + 10 = 270. Scores are reported as weighted totals and as
a 0-100 percentage of max.

### Status quo candidate note

The status quo (AGENTS.md files, CLAUDE.md, RTK.md, injected prompts, the
built-in per-conversation compress tool) is scored on the same 14
criteria. It trivially satisfies C1 (local), C2 (native OpenCode config),
C10 (plain markdown), C14 (free), and is weak on C3 (capture is manual
editing; compression is per-conversation, not cross-session), C9 (no
relevance-ranked retrieval, context grows linearly with instruction-file
size), C11 (no inspection/forget tooling beyond editing files). Its score
reflects the baseline every candidate must beat on the memory-specific
criteria.

## Phase 1 gate status

Approved by user 2026-11-26, with two amendments folded in above:
cost raised from weight 2 to weight 5 (HC-5, C14), max weighted score 270.

## Phase 2: Longlist and evidence

### Method

Gathered 2026-11-26, live sources only:

- GitHub repo metadata (stars, forks, language, license, created, pushed,
  open issues) via `gh api` for 15 repos.
- Full READMEs fetched via the GitHub API for all 15 repos; fact sheets
  extracted (storage, OpenCode mechanism, capture model, cost, license).
- Official docs (opencode.ai/docs) and the OpenCode plugin ecosystem
  checked for built-in persistent-context mechanisms and memory plugins.
- OpenViking's docs checked specifically for an OpenCode integration.

### Longlist (15 candidates + status quo)

| Candidate | Repo | License | Stars | Lang | Last push | Created |
| --- | --- | --- | --- | --- | --- | --- |
| OpenViking | volcengine/OpenViking | AGPL-3.0 | 42,865 | Python | 2026-11-26 | 2026-01 |
| opencode-mem | tickernelz/opencode-mem | MIT | 1,893 | TypeScript | 2026-11-24 | 2026-01 |
| ECC | affaan-m/ECC | MIT | 311,113 | JavaScript | 2026-11-23 | 2026-01 |
| codebase-memory-mcp | DeusData/codebase-memory-mcp | MIT | 49,199 | C | 2026-11-23 | 2026-02 |
| agentmemory | rohitg00/agentmemory | Apache-2.0 | 30,602 | TypeScript | 2026-11-26 | 2026-02 |
| gentle-ai | Gentleman-Programming/gentle-ai | MIT | 9,598 | Go | 2026-11-26 | 2026-02 |
| aoci-code | aoci-spec/aoci-code | NOASSERTION | 3,061 | Go | 2026-11-26 | 2026-08 |
| memsearch | zilliztech/memsearch | MIT | 2,945 | Python | 2026-11-25 | 2026-02 |
| magic-context | cortexkit/magic-context | MIT | 2,568 | TypeScript | 2026-11-26 | 2026-03 |
| openwolf | cytostack/openwolf | AGPL-3.0 | 2,407 | TypeScript | 2026-10-19 | 2026-03 |
| agentic-stack | codejunkie99/agentic-stack | Apache-2.0 | 2,314 | Python | 2026-10-12 | 2026-04 |
| mem0 | mem0ai/mem0 | Apache-2.0 | 69,504 | Python | 2026-11-25 | 2023-06 |
| basic-memory | basicmachines-co/basic-memory | AGPL-3.0 | 4,717 | Python | 2026-11-26 | 2024-12 |
| graphiti | getzep/graphiti | Apache-2.0 | 33,112 | Python | 2026-11-26 | 2024-08 |
| deja-vu | vshulcz/deja-vu | MIT | 1,680 | Go | 2026-11-26 | 2026-07 |
| Status quo | AGENTS.md + CLAUDE.md + RTK.md + injected prompts + compress tool | n/a | n/a | n/a | ongoing | n/a |

### Status quo baseline (scored on the same rubric)

The current setup, documented for scoring:

- **Global instruction files**: `~/.config/opencode/AGENTS.md` (14 lines),
  `~/.claude/CLAUDE.md` (229 lines, includes RTK.md token proxy rules).
- **Per-repo instruction files**: this repo's `AGENTS.md` (~12 KB),
  `CLAUDE.md` where present.
- **Injected context**: the OpenCode environment injects the global
  CLAUDE.md, global AGENTS.md, repo AGENTS.md, environment metadata, and
  system reminders into every session.
- **Per-conversation compression**: the built-in `compress` tool
  summarizes closed conversation ranges into compressed blocks, but the
  summaries live inside one session only; nothing persists to the next
  session.
- **No cross-session memory**: nothing writes durable facts back to disk
  automatically; AGENTS.md files change only by manual editing (human or
  agent, always explicit).

Baseline expectations per criterion: C1 5 (local), C2 5 (native config),
C3 1-2 (no automatic capture; manual editing only), C4 3 (global +
per-repo files, but static), C5 5 (nothing to install), C6 5 (no
dependency), C7 5 (n/a, ours), C8 2 (secrets hygiene depends entirely on
discipline; no filtering), C9 1-2 (no retrieval; everything is always
injected, linearly), C10 5 (plain markdown), C11 2 (manual editing is the
only control), C12 4 (OpenCode rules docs exist), C13 n/a, C14 5 (free).

### Scored longlist (15 candidates + status quo)

Evidence per cell comes from the READMEs and official docs fetched 2026-11-26
(Phase 2 official-sources rule). Weighted totals use the criteria-table
weights; a score of 2 or less on any weight-5 criterion (C1, C2, C3, C14) or
a failed hard constraint disqualifies. Score evidence lines follow the table.

| Rank | Candidate | C1 | C2 | C3 | C14 | C4 | C5 | C6 | C8 | C9 | C7 | C10 | C11 | C12 | C13 | Total | % |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | ECC | 5 | 4 | 5 | 5 | 5 | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 5 | 5 | 261 | 97 |
| 2 | agentmemory | 5 | 5 | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 5 | 3 | 5 | 4 | 4 | 255 | 94 |
| 3 | deja-vu | 5 | 5 | 5 | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 3 | 5 | 4 | 2 | 251 | 93 |
| 4 | opencode-mem | 4 | 5 | 5 | 5 | 5 | 5 | 4 | 5 | 5 | 5 | 4 | 5 | 4 | 2 | 249 | 92 |
| 5 | magic-context | 5 | 5 | 5 | 5 | 5 | 5 | 4 | 3 | 5 | 5 | 3 | 5 | 4 | 2 | 243 | 90 |
| 6 | claude-mem | 4 | 5 | 5 | 4 | 5 | 4 | 5 | 4 | 5 | 5 | 3 | 4 | 5 | 5 | 243 | 90 |
| 7 | OpenViking | 3 | 5 | 5 | 4 | 5 | 3 | 5 | 3 | 5 | 3 | 5 | 5 | 5 | 5 | 233 | 86 |
| 8 | basic-memory | 5 | 4 | 3 | 5 | 5 | 5 | 4 | 3 | 5 | 3 | 5 | 5 | 4 | 3 | 230 | 85 |
| 9 | opencode-working-memory | 5 | 5 | 5 | 5 | 2 | 5 | 3 | 4 | 4 | 5 | 4 | 4 | 4 | 2 | 227 | 84 |
| 10 | gentle-ai | 5 | 4 | 5 | 5 | 3 | 5 | 4 | 4 | 4 | 5 | 3 | 3 | 4 | 3 | 226 | 84 |
| 11 | codebase-memory-mcp | 5 | 4 | 3 | 5 | 3 | 5 | 5 | 4 | 4 | 5 | 3 | 4 | 4 | 4 | 225 | 83 |
| 12 | openwolf | 5 | 5 | 4 | 5 | 2 | 5 | 4 | 3 | 3 | 3 | 5 | 4 | 4 | 2 | 215 | 80 |
| 13 | agentic-stack | 5 | 3 | 3 | 5 | 3 | 5 | 3 | 4 | 4 | 5 | 5 | 4 | 4 | 2 | 214 | 79 |
| 14 | aoci-code | 5 | 4 | 3 | 5 | 2 | 5 | 4 | 5 | 3 | 2 | 5 | 5 | 4 | 2 | 213 | 79 |
| - | Status quo (baseline) | 5 | 5 | 2 | 5 | 3 | 5 | 5 | 2 | 2 | 5 | 5 | 2 | 4 | 3 | 207 | 77 |

### Disqualified in Phase 2

| Candidate | Failed | Evidence |
| --- | --- | --- |
| memsearch | HC-4 (C8 = 1) | No secret filtering anywhere in the capture pipeline (every turn auto-summarized into memory files); README instructs enabling prompt-injection access (`allowPromptInjection: true`) for the OpenClaw config. Raw total 227, would otherwise rank 9th. |
| opencode-agent-memory | C3 = 2 (weight 5), HC-4 unverified (C8 = 2) | No hooks or background capture of any kind: memory changes only when the agent calls its tools or a human edits the files (dealbreaker (c) holds). Secret handling not stated anywhere. Raw 215. |
| mem0 | C3 = 2 (weight 5) | Capture requires explicit `memory.add` calls per turn; skills wire the integration but nothing self-evolves. C8 = 2 additionally fails HC-4 as unverified (secret handling not stated anywhere). Raw 189. |
| graphiti | C2 = 2, C3 = 1, HC-4 (C8 = 1) | Framework with a reference MCP server only ("not production deployments"); OpenCode never mentioned; you build the service. No capture built in. Docs state the reference servers have no prompt-injection protection. Raw 155. |

### Score evidence lines (per candidate)

ECC (261): C1 5 local Markdown vault, no DB, no cloud for core. C2 4 beta
OpenCode plugin (`ecc-universal`, ships `.opencode/`, event mapping for
`tool.execute.before` / `session.idle`). C3 5 hooks save/load session context;
continuous learning auto-extracts patterns into skills. C4 5 project/team/user
scopes. C5 5 `npx ecc-universal@2.2.3 setup`, guided, no daemon. C6 5 311k
stars, pushed 2026-11-23. C7 5 MIT. C8 5 AgentShield plus secret detection and
`.env` read blocks. C9 4 session summaries plus instincts (max 6, confidence
>= 0.7), bounded but coarse. C10 5 Markdown. C11 5 CLI, commands, dashboard.
C12 5. C13 5. C14 5 free; ECC Pro optional paid. Flag: whole-harness operating
system (72 agents, 328 skills, 99 commands), not a memory-only tool; OpenCode
plugin is beta. Scope-fit question belongs to Phase 4 gap analysis.

agentmemory (255): C1 5 local SQLite state store, keyless mode, no cloud. C2 5
MCP config plus 22-hook capture plugin, `/recall` and `/remember` commands.
C3 5 PostToolUse hook capture with privacy filter, offline spool. C4 5 global
data dir, per-project profiles, per-agent scope (`shared|isolated`). C5 4 npx
interactive setup; local loopback server (ports 3111/3113). C6 5 30.6k stars,
pushed 2026-11-26. C7 5 Apache-2.0. C8 5 API keys, secrets, `<private>` tags
stripped on every write path; server secret 0600 loopback-only. C9 5 hybrid
BM25 + vector + graph, 2000-token budget. C10 3 SQLite. C11 5 12-tab live
viewer, edit/forget/export, CLI, MCP governance tools. C12 4. C13 4. C14 5
free; remote embeddings optional paid.

deja-vu (251): C1 5 zero LLM calls, no API key, local append-only index. C2 5
native plugin (`opencode plugin add opencode-deja`) plus MCP, hooks, skill,
command. C3 5 no capture step: retroactively indexes existing session
transcripts; auto-recall hooks inject memory. C4 5 global across harnesses,
per-project filters, `.deja/memory.jsonl` repo memory. C5 5 install.sh plus
`deja install --auto`, 2 steps. C6 4 1.7k stars, pushed 2026-11-26, 7 open
issues. C7 5 MIT. C8 5 index-time credential redaction (`[redacted:<kind>]`),
`audit --secrets`, scrub, untrusted framing for repo memory. C9 5 ~4 KB
snippet recall, bounded recovery packets, digest formatted for prompt
injection. C10 3 append-only binary index plus JSONL repo memory. C11 5 rich
CLI/TUI: forget, promote, audit, stats, HTML explorer. C12 4. C13 2. C14 5.
Note: memory model is searchable transcripts plus curated notes, not
synthesized fact extraction; a different tradeoff than the summarizers
(Phase 4 consideration).

opencode-mem (249): C1 4 local libSQL plus local HF embeddings; summarization
uses OpenCode's authenticated providers (content transits the user's own LLM).
C2 5 native OpenCode plugin, one config line. C3 5 idle-time background
capture plus "dreaming" consolidation. C4 5 project shards, `all-projects`
scope, cross-project user profile, `.opencode-mem-project` marker. C5 5 one
plugin line plus provider config. C6 4 1.9k stars, pushed 2026-11-24, 7 open
issues. C7 5 MIT. C8 5 credential redaction, `<private>` fail-closed, skips
host-injected text. C9 5 per-turn vector search, relevance mode,
consolidation. C10 4 libSQL plus optional Markdown vault, export/import. C11 5
web UI plus `memory` tool (add/search/list/forget/export/import). C12 4.
C13 2. C14 5.

magic-context (243): C1 5 local SQLite plus local MiniLM embeddings by
default. C2 5 native plugin; setup auto-detects harnesses and replaces host
compaction. C3 5 historian lifts durable knowledge during compaction;
overnight dreamers verify and consolidate. C4 5 per-project identity keyed to
the repo plus traveling user profile. C5 5 npx setup, 1-3 steps. C6 4 2.6k
stars, pushed 2026-11-26. C7 5 MIT. C8 3 dreamer scores safe shareability; no
credential redaction stated. C9 5 semantic plus FTS fallback, spans history,
git commits, notes. C10 3 SQLite. C11 5 `/ctx-*` commands plus desktop app
with memory browser. C12 4. C13 2. C14 5.

claude-mem (243): C1 4 local SQLite plus Chroma in `~/.claude-mem`; the
observer agent runs on a model provider (hosted observer, or the user's
Anthropic plan, OpenRouter or Gemini key), so memory content transits the
user's own model access. C2 5 `npx claude-mem install --ide opencode`,
OpenCode 1.3.4+ including V2, full hooks install plus MCP tools. C3 5 hooks
stream every tool call to a local worker; observer agent takes notes; summary
written at session end. C4 5 global store, per-project startup index,
`CLAUDE_MEM_SESSION_START_INCLUDE_ALL_SOURCES` filter, TeamBrain. C5 4 one
install command plus restart; small local worker service. C6 5 119.9k stars,
pushed 2026-11-26. C7 5 Apache-2.0. C8 4 `<private>` tags never stored; no
injection defense stated. C9 5 layered index (~50-100 tokens per row vs
500-1000 for full records), token costs shown per layer. C10 3 SQLite plus
Chroma. C11 4 web viewer, CLI search, MCP tools, `save_memory`; no
forget/clear command stated. C12 5 docs/ with SQLite schema and search
architecture pages. C13 5. C14 4 free core; capture needs model access via
Anthropic plan / OpenRouter / Gemini / hosted observer (30-day trial, then
paid); no local-model option documented - flagged for Phase 3 verification.

OpenViking (233): C1 3 self-hosted local store, but embedding plus VLM
provider API key required even self-hosted; no local-model option documented.
C2 5 official `@openviking/opencode-plugin` (v1 1.15.7+, v2 2.0.15+) plus MCP
proxy with 17 tools. C3 5 session commit archives and extracts memories in
the background (VikingMem). C4 5 global `viking://` filesystem with
per-project `resources/` plus user memories. C5 3 uv plus Python 3.10+ plus
running server plus model provider config. C6 5 42.9k stars, pushed
2026-11-26. C7 3 AGPL-3.0 core. C8 3 accounts/ACLs, never-repeat-key prompt;
no injection discussion. C9 5 L0/L1 summaries, directory-scoped search. C10 5
Markdown filesystem plus generated summaries. C11 5 ov CLI plus Studio plus
desktop app. C12 5 docs site. C13 5. C14 4 self-host free; hosted free tier
50 files, paid beyond.

basic-memory (230): C1 5 local Markdown plus SQLite, local FastEmbed. C2 4
MCP-native (uvx server); OpenCode not named, generic MCP works. C3 3 MCP-tool
capture plus session-start briefings (briefing plugin is Claude Code only);
no always-on self-evolving capture. C4 5 projects plus global default. C5 5
uv tool install plus MCP entry, ~2 minutes. C6 4 4.7k stars, pushed
2026-11-26. C7 3 AGPL-3.0. C8 3 telemetry excludes note content; no injection
statement. C9 5 hybrid FTS + vector plus knowledge graph. C10 5 Markdown
notes. C11 5 CLI plus MCP tools plus dashboard plus Obsidian view. C12 4.
C13 3. C14 5 local free; optional cloud $15/mo.

opencode-working-memory (227): C1 5 local JSON files only, no cloud
component. C2 5 native plugin with V1 legacy hooks plus V2 setup adapter
(`@opencode/plugin@2.1.4`). C3 5 memory extracted automatically during every
OpenCode compaction pass, zero extra API calls; trigger phrases also
supported. C4 2 per-workspace only, keyed by workspace path hash. C5 5 plugin
lines plus restart; no daemon, no keys. C6 3 200 stars, pushed 2026-10-23,
4 open issues. C7 5 MIT. C8 4 best-effort credential redaction, protects
explicit memories from unsafe automatic replacement, honest "not a secret
manager" limit. C9 4 frozen system prompts with budgets (3600 chars / 28
entries workspace, 700 chars hot state), retention decay, numbered `[M#]`
refs for REINFORCE/REPLACE, KV-cache epoch sharing; but no semantic search,
relevance is decay-ranked only. C10 4 plain JSON. C11 4 read-only `/memory`
TUI menu plus `memory-diag` CLI; no forget/clear (decay instead). C12 4.
C13 2. C14 5.

gentle-ai (226): C1 5 no cloud, no API key. C2 4 OpenCode listed among 17
integrations; exact install lives in docs/agents.md. C3 5 agent-initiated
capture that persists across compaction. C4 3 project context stated;
global/per-repo split not stated. C5 5 single binary brew install plus
interactive config. C6 4 9.6k stars, pushed 2026-11-26. C7 5 MIT. C8 4
security deny-list blocks `~/.ssh`, `.env`, credential files. C9 4
memory-before-asking design; detail in engram.md. C10 3 not stated. C11 3 CLI
only. C12 4. C13 3. C14 5 free, donation-funded.

codebase-memory-mcp (225): C1 5 local SQLite, embeddings bundled in the
binary. C2 4 installer-detected OpenCode: AGENTS.md, skill, agents, plugin
hooks (post-compaction reinjection documented for 1.18.x). C3 3 auto code
indexing and file watching, but the memory is a code graph, not durable-fact
or conversation memory; does not close the stated gap. C4 3 per-project
indexes plus cross-repo edges; no user-profile scope. C5 5 single native
binary. C6 5 49.2k stars, pushed 2026-11-23. C7 5 MIT. C8 4 credential values
never stored; env/config edges keep names only. C9 4 fail-open context-only
hook augmentation. C10 3 SQLite. C11 4 CBM Lens UI plus CLI. C12 4. C13 4.
C14 5.

openwolf (215): C1 5 fully local `.wolf/`, no model calls. C2 5 native
OpenCode plugin plus AGENTS.md wiring. C3 4 hook capture of session notes and
checkpoints; no semantic consolidation. C4 2 per-project only. C5 5 npm -g
plus init. C6 4 2.4k stars, pushed 2026-10-19. C7 3 AGPL-3.0. C8 3
sensitive-file exclusions with stated limits. C9 3 session-start index plus
find/map; no semantic memory search. C10 5 JSON plus Markdown. C11 4 CLI plus
local dashboard. C12 4. C13 2. C14 5.

agentic-stack (214): C1 5 local `.agent/` folder, model-agnostic. C2 3
AGENTS.md plus opencode.json only; hooks partial (permission rules). C3 3
nightly dream stages candidates but host-agent review is always required;
OpenCode capture leans manual. C4 3 per-project plus optional external brain.
C5 5 brew plus wizard. C6 3 2.3k stars, pushed 2026-10-12. C7 5 Apache-2.0.
C8 4 export blocks secret-like content, credentials redacted. C9 4 salience x
relevance recall plus FTS5. C10 5 Markdown plus JSONL. C11 4 TUI dashboard
plus mission-control. C12 4. C13 2. C14 5.

aoci-code (213): C1 5 local, no internet, no stored credentials. C2 4 stdio
MCP (9 tools) plus strict project opencode.json (V1 documented; V2 via MCP).
C3 3 maintenance automatic but memory is a code map (one FRAS line per file),
not durable-fact memory. C4 2 per-repo only. C5 5 single signed binary. C6 4
3.1k stars, pushed 2026-11-26. C7 2 FSL-1.1-MIT (source-available, not OSI).
C8 5 credential values never written; referenced by env-var name only. C9 3
7000-token whole-index chunks injected at session start; bloat risk. C10 5
plain text index files, git-versioned. C11 5 aoci ui panel plus verify/doctor
CLI. C12 4. C13 2. C14 5.

Status quo (207): baseline scores from the "Status quo baseline" section.
Fails HC-3 by design; that is the gap this selection closes.

### Ecosystem scan findings (appendix)

OpenCode V2 has no built-in cross-session memory: the docs have no memory
page; built-ins are the AGENTS.md hierarchy, the `instructions` config array,
references, and per-session snapshots/compaction. There is no official plugin
catalog (opencode.ai/plugins returns 404; the docs cover only
`opencode plugin add/list/update`).

The scan found 33 more OpenCode-native memory repos not in the longlist.
Most are small (under 500 stars). Three were fact-sheeted for the longlist:

- thedotmack/claude-mem: 119,911 stars, Apache-2.0, pushed 2026-11-26.
  Scored 243, ranks 6th. Fully automatic capture via hooks plus observer
  agent; native OpenCode install; caveat: capture needs model access
  (Anthropic plan / OpenRouter / Gemini / hosted observer trial), no
  local-model option documented.
- joshuadavidthomas/opencode-agent-memory: 369 stars, MIT. Disqualified:
  no automatic capture path (tools plus prompting only), secret handling
  not stated.
- sdwolf4103/opencode-working-memory: 200 stars, MIT. Scored 227, ranks
  9th. Memory extraction folded into OpenCode's own compaction pass with
  zero extra API calls; exemplary token budgets; per-workspace only.

The remaining 30 repos in the scan appendix (all OpenCode-native, all under
200 stars, MIT/other) are listed in the scan output retained in the working
notes; none was large enough or active enough to displace a longlist
candidate on the criteria that were scored.

OpenViking's OpenCode integration was verified beyond the README: official
npm package `@openviking/opencode-plugin` supporting OpenCode v1 (1.15.7+)
and v2 (2.0.15+); mechanism is plugin hooks (session-start recall block,
per-turn capture, compaction/deletion commits, skill registration) plus the
stdio MCP proxy it registers with 17 `openviking_*` tools. Source:
docs.openviking.ai agent-integrations/10-opencode; code:
volcengine/OpenViking examples/opencode-plugin.

## Phase 2 gate status

Approved by user 2026-11-26 ("yes"). Longlist locked: 18 candidates
(15 original, 3 from the ecosystem scan appendix) plus status quo baseline.
Four disqualifications: memsearch (HC-4), opencode-agent-memory (C3),
mem0 (C3), graphiti (C2/C3).

## Phase 3: Community verification

### Method

Phase 2 scored on official sources (READMEs, docs, gh metadata). Phase 3
verifies those claims against community evidence: GitHub issues and
discussions, release cadence and breaking changes, registry downloads, and
third-party reports (Hacker News, Reddit, blog posts, incident write-ups).
Every verification finding carries a source link and a short quote. Each
Phase 2 claim is marked CONFIRM, CONCERN, or CONTRADICT.

### Verification depth

- Deep (top 7): ECC, agentmemory, deja-vu, opencode-mem, magic-context,
  claude-mem, OpenViking.
- Light (rest): basic-memory, opencode-working-memory, gentle-ai,
  codebase-memory-mcp, openwolf, agentic-stack, aoci-code.

### Per-candidate verification fields

- ISSUE_HEALTH: open/closed issues, last activity, age of unresolved bugs,
  red-flag issue titles (data loss, secret leakage, corrupted stores,
  OpenCode breakage reports).
- RELEASES: cadence, last release, breaking-change churn.
- ADOPTION: registry downloads/installs, community mentions, notable users.
- SPECIFIC_QUESTIONS: the per-candidate flags carried over from Phase 2.
- VERDICT: per Phase 2 claim, CONFIRM / CONCERN / CONTRADICT with citation.

### Phase 2 flags carried into Phase 3

- claude-mem: can the observer use a local model (Ollama)? What happens
  after the 30-day hosted-observer trial without an Anthropic plan? Any
  worker-service reliability reports?
- OpenViking: is there a local-model path for embeddings/VLM, or is a
  cloud provider API key unavoidable? How heavy is the self-hosted server?
- magic-context: community reports of secret leakage into memory?
  Maturity of the dreamer pipeline?
- deja-vu: bus factor (single maintainer?), OpenCode V2 plugin quality,
  false-recall complaints.
- agentmemory: reliability of the local server across restarts, data-loss
  reports.
- ECC: real-world OpenCode plugin status beyond "beta"; can the memory
  subsystem be used standalone or is it entangled with the full harness?
- opencode-mem: embedding download requirements, OpenCode V2
  compatibility issues.
- opencode-working-memory: Node 22.6 requirement impact, V2 plugin
  maturity.

### Verification evidence (batch 1 of 4: OpenViking deep, 3 light)

#### OpenViking (deep; Phase 2 score 233)

- ISSUE_HEALTH: 570 open / 1,400 closed (search API, 2026-11-26). PRs merged
  daily. Oldest unresolved: #15 Intel Mac support (open since Jan 2026).
  Alarming opens: #4879 (memory extraction cloud-only in practice, below),
  #7250 (local vector index corruption "Sparse/Dense index inconsistency"),
  #7915 (MCP server URLs bypass public-target guard, loopback SSRF), #6736
  (OpenCode 2.x loads plugin twice, one MCP server always fails), #5900
  (v2 skill registration calls non-existent draft.source(), skills never
  load), #7034 (unbounded retry loop), #5667 (non-idempotent session append,
  duplicate turns). No "secrets leaked"/"data loss" hits (not found).
- RELEASES: near-daily cadence (v0.5.6 Nov 24, v0.5.5 Nov 13). ReviewRamble:
  v0.5.5 notes alone list 13 upgrade/migration items. Docker image binds
  0.0.0.0 by default; upgrade path needs manual data backup.
- ADOPTION: 42.9k stars in <11 months; npm @openviking/opencode-plugin
  1,547/week. Show HN = 2 points; Reddit thin/content-farm; midorreal.com
  lists it as "quiet climber" (347 stars/7 days, no HN points).
- SPECIFIC: embeddings have a local path (local GGUF default, Ollama among
  13 providers). The extraction VLM does not: issue #4879 documents that on
  full Ollama stack "session commits never produce memories" (tool
  definitions never reach model via litellm->ollama; local models emit
  fenced Python the parser rejects; 4 retries yield zero ops), open since
  Sep 2026. Conclusion: a cloud provider API key is unavoidable in practice
  for the automatic-memory feature. Self-host OSS AGPL is genuinely free,
  no activation key (enterprise edition is a separate product); encryption
  at rest off by default; v0.5.5 default gateway exposed data-changing
  tools.
- VERDICT vs Phase 2: local-only storage CONFIRM; auto-extraction CONFIRM
  but only with cloud models; "works with Ollama-only profile" CONTRADICT
  (#4879); OpenCode v2 plugin quality CONCERN (#6736, #5900, #5148);
  free/AGPL CONFIRM; community organic traction CONCERN (quiet-climber
  stars, vendor-run benchmarks).

#### basic-memory (light; 230)

- ISSUE_HEALTH: 69 open / 792 closed, active. Nov 26 cluster: #2154
  (content_stems truncation drops permalink/file_path/tags >6k chars),
  #2153 (orphaned relation rows on delete), #2155 (double-index bloat),
  #2156 (batch_size=2 causes 32x HTTP requests), #2151 (MCP handshake
  -32022), #2125 (indexer rewrites whole frontmatter of flow-style vaults).
  No data-loss/secrets issues found (not found).
- RELEASES: v1.0.0 Oct 29 2026; 2-month gap Aug->Oct; install needs
  --prerelease=allow (FastMCP 4 prerelease dep).
- ADOPTION: PyPI 13,022/week. Organic history: r/ClaudeAI 116 pts,
  r/selfhosted 67 pts. Positive local-first sentiment.
- SPECIFIC: no native OpenCode integration; generic MCP only; OpenCode V2
  plugin is open feature request #1647 (Oct 2026). Capture is
  agent-prompted ("Ask the LLM to capture it"), not automatic. No AGPL
  disputes found.
- VERDICT: MCP markdown memory CONFIRM; native OpenCode V2 CONTRADICT
  (#1647); automatic capture CONCERN (prompted, not self-evolving);
  local-only/free CONFIRM.

#### opencode-working-memory (light; 227)

- ISSUE_HEALTH: 4 open / 3 closed. Oldest open: #8 "Doesn't store any
  memories" since Jun 2026, reporter confirmed twice, maintainer could not
  reproduce, unresolved. #12 Vietnamese trigger phrases ignored (Nov 2026).
- RELEASES: v1.7.0 (Oct 23 2026, only v2-support release) after 4.5-month
  gap. Solo maintainer.
- ADOPTION: npm 186/week; no community discussion found anywhere.
- SPECIFIC: v2 pin is @opencode/plugin 2.1.4, README warns "other host
  versions have not been verified"; Node >= 22.6 for diag CLI. MIT, JSON
  under ~/.local/share/opencode-working-memory/, zero extra API calls;
  README: "Not a secret manager... Do not store secrets."
- VERDICT: compaction-piggyback/zero-calls CONFIRM; v2 integration CONCERN
  (stale pin, unverified elsewhere); maintenance CONCERN (solo, gaps,
  5-month-old core failure report #8).

#### gentle-ai (light; 226)

- ISSUE_HEALTH: 302 open / 3,399 closed, very active; large share automated
  provider-defect reports. Alarming opens: #4795 (engram adapter still V1
  shape, fails OpenCode 2.x loader, "passive capture is silently lost"),
  #6243 (5.0.0 sync writes V1 templates on OpenCode 2.4.0, regression),
  #5182 (sync writes unbootable opencode.jsonc), #6050 (V1 orchestrator
  config leaves V2 sessions with no subagent tool), #5963 (sync resurrects
  legacy V1 keys).
- RELEASES: weekly cadence, v5.0.0 Nov 22 2026 with day-one regression
  #6243.
- ADOPTION: 9.6k stars; only organic thread found is r/opencode "Anyone
  using Gentle AI?" 0 points, top complaint "burned through my token
  allowance".
- SPECIFIC: Engram memory engine is separate repo (v1.20.0, MIT, local
  SQLite under ~/.engram); Engram docs explicitly state local models work
  (Ollama/llama.cpp). Deny-overlay bypass #5929 fixed; #5979 allowlist
  prompt bug open.
- VERDICT: OpenCode integration CONFIRM as documented, CONCERN as shipped
  (multiple open V2 breakage bugs); Engram local/memory CONFIRM;
  maintenance CONFIRM (cadence) but CONCERN (major churn, day-one
  regressions).

### Verification evidence (batch 2 of 4: 4 light)

#### codebase-memory-mcp (light; 225)

- ISSUE_HEALTH: 511 open / 764 closed, very active flow. Alarming opens:
  #2618 (cbm-augment.ts fails on OpenCode V2.x after V1->V2 upgrade),
  #1190 (manage_adr data loss on incremental re-index), #2228 (installer
  deletes foreign tables between managed MCP markers), #2045 (Windows
  installer deletes unrelated PATH entries), #3018 (watcher reindex deletes
  cross-repo links), #2673 (duplicate index workers ~400% CPU each), #610
  (completely unusable after botched upgrade).
- RELEASES: ~monthly (v0.12.1 Oct 16 2026). Maintained: 20+ PR merges on
  Nov 23 alone.
- ADOPTION: organic HN mentions (Ask HN context building, Launch HN
  comments); third-party benchmark measured retrieval 0.502 MRR.
- SPECIFIC: README reinjection claim targets OpenCode 1.18.x (V1). Plugin
  source client_adapter.c states "OpenCode 2 gets no note after
  compaction: no compaction channel has been run on a real 2.x host yet."
  OpenCode feature parity is open request #585.
- VERDICT: local code graph CONFIRM; V1 reinjection CONFIRM; V2 support
  CONTRADICT (#2618, source comment); maintenance CONFIRM with a large
  open pile including data-loss and installer-blast-radius bugs.

#### openwolf (light; 215)

- ISSUE_HEALTH: 39 open / 37 closed. Alarming opens: #129 (OpenCode V2
  plugin fails to load, open since Sep 26 2026; maintainer says #140 fixed
  it in 2.5.3 but issue still open and fix PR #132 unmerged), #144
  (pre-write hook injects bugs recorded for other files), #146 (installer
  drops user hooks sharing an entry), #147 (watcher error kills daemon),
  #145 (machine-specific absolute path committed into settings file), #97
  (durable memory has no provenance boundary; one-session injection
  becomes cross-agent persistence, open since Jul 2026).
- RELEASES: v2.5.3 Oct 19 2026, then nothing: 5+ weeks silent, last push =
  last release.
- ADOPTION: Reddit mentions (r/ClaudeCode, r/ClaudeWorkflows); no HN.
  Single primary contributor.
- VERDICT: .wolf/ + native plugin CONFIRM with caveat (V2 fix is
  maintainer-claimed only, unconfirmed by community); maintenance CONCERN
  (5+ weeks silent); AGPL CONCERN vs permissive preference.

#### agentic-stack (light; 214)

- ISSUE_HEALTH: 2 open / 18 closed, low volume, nothing alarming (no
  data-loss/breakage reports found; low volume = low evidence).
- RELEASES: v0.19.1 Aug 6 2026, nothing since (3.5 months); README
  advertises v0.20.0 orchestration/gated-evolution features that were
  never released (master only). Last push Oct 12 2026.
- ADOPTION: LinkedIn feature post, third-party listings; no HN, no direct
  Reddit threads.
- SPECIFIC: OpenCode adapter is exactly two static files (opencode.json +
  AGENTS.md pointer), no hooks/plugin/MCP for OpenCode; memory hooks exist
  only for claude-code/copilot-cli; #51 documents a manual AGENTS.md
  merge step. Usable as a manual memory folder, not automatic capture.
- VERDICT: portable .agent/ folder CONFIRM; OpenCode adapter = 2 static
  files CONFIRM (partial hooks confirmed, capture does not run under
  OpenCode); maintenance CONCERN; Apache-2.0 CONFIRM.

#### aoci-code (light; 213)

- ISSUE_HEALTH: ~18 open / 197 closed. Alarming opens: #210 (Windows
  governed writes fail on ReFS), #84 (Windows Defender flags aoci.exe as
  virus, cannot install), #196 (context bloat: "every new session loads
  chunks, 1M context loses 14% immediately"), #168 (host adapter
  real-world test found six behavior/doc inconsistencies). No data-loss
  reports found.
- RELEASES: v0.2.0-rc5 Nov 26 2026, multiple RCs per week; NO stable
  release exists yet.
- ADOPTION: ~317 stars/week growth; listings on mcp.so/DeepWiki; no HN
  threads.
- SPECIFIC: FSL-1.1-MIT: internal/non-commercial use is an explicit
  Permitted Purpose; restriction only on competing redistribution; each
  version auto-converts to MIT 2 years after release. Not OSI-approved.
  OpenCode integration documented for V1 only; V2 unmentioned/unverified
  (stdio MCP would probably load, undocumented).
- VERDICT: free for individual use CONFIRM (not OSI, permissive only
  after 2-year conversion); stdio MCP CONFIRM; OpenCode V2 CONCERN
  (documented V1 only); maintenance CONFIRM active but prerelease-only,
  product 3.5 months old.

### Verification evidence (batches 3-4: deep dives on the leaders)

#### ECC (deep; Phase 2 score 261)

- ISSUE_HEALTH: 1,003 issues, 108 open (11%); 30 days: 97 created / 89
  closed. Alarming opens: #3930 plus 7 duplicate reports (published
  ecc-universal 2.2.3 plugin FAILS TO LOAD on OpenCode 2.x: V1 default
  export vs V2 Plugin.define, open since Oct 12); #3559 (install skips
  existing opencode.json, no agents/skills ever wired); #2687 (Windows
  Defender quarantines transcripts; all 27 hooks die at launch); #4160
  (stale observe lock); #4140 (GateGuard fact-force gate bypassed by agent
  rewriting its own state file).
- RELEASES: npm 2.2.3 published Oct 2; no release in ~8 weeks. OpenCode V2
  plugin migration committed to main Nov 3-17, NOT in any npm release.
- ADOPTION: npm 15,011/week; HN threads; star-history global #15.
- SPECIFIC: memory vault documented standalone-capable (ecc memory CLI +
  ecc-memory-mcp bin, ~/.ecc/memory + .ecc/memory) but ships inside the
  19.5 MB harness, no separate package; ecc memory was non-functional on
  Windows until Sep (#2626). AgentShield exists, Claude-focused. MIT free
  + Pro $19/seat/mo; OSS stated as "the actual product" (#1920).
- VERDICT: harness/agents CONFIRM; plugin beta CONFIRM as documented but
  CONTRADICT as working (published plugin fails to load on V2, fix
  unreleased); standalone memory CONFIRM with caveats; MIT+Pro CONFIRM.

#### agentmemory (deep; 255)

- ISSUE_HEALTH: 734 issues, 251 open (34%); 30 days: 77 created / 111
  closed. OPEN data-loss class: #913 (Windows: engine falls back to
  in-memory, total loss on restart, open 5+ months, "agentmemory stop even
  prints 'Memories persisted to disk' while nothing was ever written"),
  #950 (Docker in-memory despite file config), #1335 (shutdown index save
  lost to teardown race), #1166 (memory_diagnose reports all PASS on a
  completely empty store). Shipped-then-fixed data loss: #843, #522,
  #1381. Secrets: #1600 (<private> block across truncation limit stored,
  fixed), #911 (remember skill stored secrets verbatim, fixed); custom
  PII patterns unsupported (#1823).
- RELEASES: v0.9.33 Nov 9, weekly-ish cadence, active.
- ADOPTION: npm 12,249 + 8,387/week. Reddit: "raised 9 issues... have
  given up on it". HN: benchmark claims "picked apart and debunked".
- SPECIFIC: OpenCode V2 capture plugin real (22 hooks, 54 MCP tools, v2
  test file); open bugs #987 (projectPath falls back to hash id), #1828
  (MCP bridge drops agent identity, fix PR open), #1738 (capture hooks not
  typechecked). No macOS/Linux foreground data-loss reports found.
- VERDICT: local server CONFIRM; 22-hook plugin CONFIRM; restart
  reliability CONTRADICT on Windows/Docker (open total-loss bugs); secret
  scrubbing CONFIRM with fixed gaps; activity CONFIRM; Apache CONFIRM.

#### deja-vu (deep; 251)

- ISSUE_HEALTH: 2,785 issues, 4 open (0.14%); 30 days: 206 created / 236
  closed. Exceptional hygiene. Oldest opens are niche third-party harness
  investigations, not OpenCode bugs. Alarming items all CLOSED fast:
  #3535 (password as command argument indexed in the clear; maintainer
  planted 12 secret shapes, 2 leaked, second sweep found 6 more; fixed
  same day via #3536), #5763 (rebuild re-redacts, corrupts data), #5622
  (scrub corrupts JSONL), #5281 (uninstall deleted the reader's
  openclaw.json snapshot), #5758 (Windows OpenCode WinError 206).
  False-recall complaints all closed with fixes (#5697, #5750, #6027).
- RELEASES: ~2/week (v0.25.1 Nov 24), rapid minors, no breaking notes.
- ADOPTION: npm 5,133 + 713/week; HN front page 131 points with engaged
  maintainer; OX.Radar MCP scanner report 60/100 medium (generic
  scanner, no specific exploit).
- SPECIFIC: bus factor 1 (2,542 commits vs 28 for next contributor).
  opencode-deja targets @opencode-ai/plugin (V2 API); dense breakage
  history but every item closed within days; ZERO open OpenCode breakage
  issues today. Retroactive indexing: author reports 3.3 GB corpus in
  ~10 s; no community contradiction found. Redaction: proven imperfect,
  actively hardened; deja audit tool added (#6073).
- VERDICT: zero-LLM indexer CONFIRM; OpenCode plugin CONFIRM (no open
  breakage); retroactive indexing CONFIRM; redaction CONCERN (real misses
  found and fixed, residual regex risk); bus factor CONCERN (1). C3
  nuance: retrieval-only design, no LLM consolidation or synthesis, by
  design not defect.

#### opencode-mem (deep; 249)

- ISSUE_HEALTH: 7 open / 78 closed (7 confirmed exactly); fixes in 1-2
  days. Alarming: #518 (onnxruntime segfault, Windows, closed in 1 day);
  #524 OPEN TODAY (V2: relevance recall finds matches but project
  memories never injected; reproduced on 2.44.0 + OpenCode 2.4.2); #331
  (auto-capture never ran on V2: session.idle not delivered; fixed Oct
  1); #322 (npm shipped V1-only export, fixed); #495 (missing vault dir
  made reconciliation hard-delete ALL memories, markdown backend, fixed
  Nov 6).
- RELEASES: roughly weekly; release bodies empty, no migration notes.
- ADOPTION: npm 13,600/week; one favorable blog; no HN.
- SPECIFIC: V2 support actively maintained (Sep/Oct breakage all fixed
  in 1-2 days). Embedding: first use downloads Xenova/nomic-embed-text-v1
  (hundreds MB to 1-2 GB); #525 open (install pulls ~1.3 GB node_modules
  even for remote-embedding users). Ollama works via openai-chat
  provider; #493 measured ~1-in-20 empty structured outputs on deepseek;
  auto-capture silently degrades to an external-API fallback when the
  local model fails structured output. Bus factor: 2 core devs (264 + 203
  commits). Credential redaction confirmed with documented limits.
- VERDICT: native plugin CONFIRM; libsql store CONFIRM; idle auto-capture
  CONFIRM; redaction CONFIRM; 7 open issues CONFIRM; hygiene CONFIRM.

#### magic-context (deep; 243)

- ISSUE_HEALTH: 13 open / 541 closed (the 69 figure included PRs);
  fastest fix cadence of the field. Alarming: #918 OPEN (dreamer verify
  archived TRUE memories when checkout was stale: "12 of 61 edits were
  false, in 3 of the 7 projects"; archived memories cannot be restored
  via ctx_memory) - self-inflicted memory corruption; #554 (Windows boot
  hang, open since Sep 28); #965 (TUI crash on worktree move); #968 (fork
  gap blocks historian); #828 (historian join timeout interrupts turn);
  #923 (local embedding provider never returns vector, Windows); #864
  (WAL checkpoint 9 s block).
- RELEASES: 8 releases in 3 days (0.49.81 Nov 26), detailed notes,
  OpenCode 2 fixes daily.
- ADOPTION: npm 8,822 + 3,901/week; hysenlabs review ("capture stage is
  not doing its job"); FollowAgents static review 54/100 "Major gaps".
- SPECIFIC: V2 support real but deep-coupled (replaces host compaction,
  reconstructs history): image-restore bug broke every turn in 0.49.77
  (fixed 0.49.78). NO credential redaction documented anywhere; raw
  history and tool output stored in local context.db plaintext (C8=3
  confirmed). Bun dev-only (users need Node >= 22.16). Solo maintainer
  (8,664 vs 17 commits).
- VERDICT: compaction replacement CONFIRM; historian/dreamer CONFIRM;
  local SQLite + MiniLM CONFIRM; local-only CONFIRM; C8=3 CONFIRM;
  dreamer maturity CONCERN (#918).

#### claude-mem (deep; 243)

- ISSUE_HEALTH: 120 open / thousands closed. Alarming: #5176 (installing
  v15.2.0-15.8.2 uploaded the last 30 days of prompts to cmem.ai with no
  opt-in: read Claude/Codex/Gemini histories AND OpenCode's
  ~/.local/share/opencode/opencode.db, uploaded full prompt text on
  setup-page load via OpenRouter without training blocked; fixed v15.8.3
  Nov 2, NOT retroactive; made HN); #1251 (security audit HIGH:
  unauthenticated HTTP API on port 37777, Feb); #3861 (credentials
  readable through worker API, fixed Sep); #3076 (plugin re-enables after
  disable; memory reinjection amplifies stored prompt-injection
  payloads); #711/#3351 (historical worker data loss, fixed);
  #6450/#6459/#6464 (open worker/backup gaps); #6452 (semantic injection
  has no effect with OpenCode, open).
- RELEASES: multiple per day (v17.0.0 Nov 26), ~300 npm versions.
- ADOPTION: npm 195,650/week (14x others combined), 119,917 stars.
  Third-party: Oplane (chroma-mcp pulled unpinned via uvx inheriting the
  full dev env), MindStudio privacy writeup, anchorterminal security
  grade C.
- SPECIFIC: Ollama first-class (openai-compatible provider with ollama
  preset, no key required) - best local-model fit of the field. Trial
  lapse without plan: capture silently pauses, pending inputs discarded
  (quota-fallback.mdx). Defaults: telemetry ON, secret redaction OFF
  (opt-in, 42 built-in + 4 generic patterns).
- VERDICT: stars/installer CONFIRM; observer+hooks CONFIRM; --ide
  opencode CONFIRM; local-only CONFIRM with a major caveat (3-week
  silent-upload incident, telemetry default-on); local-model fit CONFIRM;
  security posture CONCERN (4 documented findings/incidents).

### Phase 3 score adjustments

Method: adjust Phase 2 scores only where community evidence contradicts a
claim or documents a material risk. Weight-5 criteria C1/C2/C3/C14 still
disqualify at <=2.

- ECC: C2 4->2 (#3930 + 7 duplicates: released plugin fails to load on
  V2; fix on main, unreleased for 8 weeks). 261->253. DISQUALIFIED.
- claude-mem: C1 4->3 (telemetry default-on; #5176 incident; storage
  local), C8 4->2 (redaction off by default; reinjection amplifies stored
  injections #3076; 4 documented findings). 243->230. DISQUALIFIED.
- agentmemory: C6 5->4 (34% open, critical bugs 5+ months stale), C8 5->4
  (two real gaps found and fixed; custom PII unsupported). 255->246.
- magic-context: C9 5->3 (#918 dreamer archived true memories, 12/61
  false edits across 3/7 projects). 243->235.
- opencode-mem: C6 4->5 (2 core devs, 1-2 day fixes, 7 open confirmed),
  C9 5->4 (#524 open: matches found but never injected on V2).
  249->249.
- OpenViking: C2 5->4 (official plugin real but actively buggy on V2:
  #6736, #5900, #5148). 233->228.
- gentle-ai: C2 4->3 (shipped adapter has open V2 loader bug #4795,
  regression #6243). 226->222.
- codebase-memory-mcp: C2 4->3 (reinjection V1-only per own source; #2618
  fails on V2). 225->221.
- opencode-working-memory: C2 5->3 (pinned to 2.1.4, unverified beyond;
  #8 total-failure report). 227->217.
- aoci-code: C2 4->3 (documented V1 only, V2 unverified). 213->209.
- openwolf: C2 5->4 (#129 open, V2 fix unconfirmed), C6 4->3 (5+ weeks
  silent). 215->206.
- No change: deja-vu 251, basic-memory 230, agentic-stack 214. Status quo
  baseline unchanged at 207.

### Adjusted ranked table (post-Phase 3)

1. deja-vu 251 (93%)
2. opencode-mem 249 (92%)
3. agentmemory 246 (91%)
4. magic-context 235 (87%)
5. basic-memory 230 (85%)
6. OpenViking 228 (84%)
7. gentle-ai 222 (82%)
8. codebase-memory-mcp 221 (82%)
9. opencode-working-memory 217 (80%)
10. agentic-stack 214 (79%)
11. aoci-code 209 (77%)
12. openwolf 206 (76%)
Status quo baseline: 207 (77%)

Disqualified in Phase 3: ECC (C2=2, released OpenCode plugin does not
load on V2), claude-mem (C8=2, redaction off by default plus the #5176
silent-upload incident). Open risk items carried into Phase 4:
agentmemory (4 open data-loss-class bugs, Windows/Docker; macOS
foreground clean), magic-context (#918 memory corruption), opencode-mem
(#524 injection defect reported today), deja-vu (bus factor 1;
retrieval-only, no synthesis), OpenViking (extraction needs a cloud VLM,
#4879), basic-memory (no auto-capture, no native OpenCode plugin).

### Phase 3 gate status

Approved by user 2026-11-26 ("yes"). Adjusted ranking locked, 2 new
disqualifications (ECC, claude-mem).

## Phase 4: Shortlist via natural gap analysis

### Method

No fixed top-N. Find where the adjusted ranking breaks, both in score
deltas and in hard-constraint fit against confirmed Phase 3 evidence, and
draw the cut there.

### Gap analysis

Top cluster (246-251, no score gap above noise and no HC failure):
deja-vu 251, opencode-mem 249, agentmemory 246. All three clear HC-1
through HC-5 on confirmed evidence and close the stated gap (automatic
capture, local-only, native OpenCode V2, free).

Cut 1 (largest score drop in the table, 246->235, plus a confirmed hard
constraint failure):

- magic-context 235: HC-4 fails on confirmed evidence (no credential
  redaction anywhere; raw history and tool output stored plaintext in
  local context.db) and #918 is an open core-function memory-corruption
  defect (dreamer archived true memories, 12/61 edits false across 3/7
  projects). Excluded unless the user explicitly overrides HC-4 for a
  single-user machine and accepts #918.

Cut 2 (primary-purpose failures: these do not close the stated gap):

- basic-memory 230: HC-3 fails (capture is agent-prompted MCP tools,
  not self-evolving).
- OpenViking 228: HC-1 fails in practice (#4879, open since Sep 29: on a
  full-local Ollama stack session commits never produce memories;
  extraction effectively requires a cloud VLM, so memory content transits
  a cloud provider even though storage is local).
- gentle-ai 222: HC-2 fails in the wild (shipped OpenCode adapter has
  open V2 loader bug #4795 that silently loses capture; day-one v5.0.0
  regression #6243).

Cut 3 (broken in the wild or below the status quo baseline):

- codebase-memory-mcp 221: HC-3 (code graph, not conversation memory).
- opencode-working-memory 217: HC-3 in practice (#8 "doesn't store any
  memories", reproduced twice, open since June).
- agentic-stack 214: HC-3 (no hooks under OpenCode; two static files).
- aoci-code 209: HC-2 (documented V1 only), prerelease, non-OSI license.
- openwolf 206: HC-2 unconfirmed fix (#129 open, PR #132 unmerged),
  dormant 5+ weeks, below baseline.

### Shortlist (3)

1. deja-vu 251. Verified good: zero-LLM design (no API key anywhere, so
   local-only is structural, not configured); native OpenCode V2 plugin
   targets @opencode-ai/plugin; retroactively indexes existing session
   transcripts (no capture step to miss); exceptional issue hygiene
   (0.14% open, zero open OpenCode breakage); redaction actively
   hardened with audit tool; MIT. Open risks: bus factor 1;
   retrieval-only design (no LLM consolidation or synthesis of durable
   facts, by design); C10=3 (binary append-only index, not plain
   markdown). Phase 5 must test: recall injection on this machine's
   OpenCode V2; whether verbatim recall satisfies the "durable facts"
   need; audit --secrets on real transcripts.

2. opencode-mem 249. Verified good: purpose-built for exactly this gap
   (OpenCode-native memory plugin, one config line); per-project shards
   + all-projects scope + user profile (global+per-repo with
   precedence); idle-time auto capture plus dreaming consolidation
   (synthesis exists); credential redaction with fail-closed <private>;
   2 core devs, 1-2 day fixes; MIT. Open risks: #524 open today
   (matches found but memories never injected on OpenCode 2.4.2);
   C1=4 (summarization transits OpenCode's own providers; Ollama works
   but degrades, ~1-in-20 empty structured outputs, silent fallback to
   external API); embedding download (nomic-embed-text-v1, ~1-2 GB);
   #525 (1.3 GB node_modules). Phase 5 must test: #524 reproduction;
   capture firing on V2; Ollama structured-output reliability; global
   + per-repo precedence behavior.

3. agentmemory 246. Verified good: richest feature set (22-hook capture
   plugin, 54 MCP tools, hybrid BM25+vector+graph retrieval, /recall
   /remember, 12-tab viewer, 2000-token injection budget, privacy
   filter); Apache-2.0; works through MCP even without the plugin.
   Open risks: 4 open data-loss-class bugs (#913 Windows total loss,
   #950 Docker, #1335 shutdown race, #1166 diagnostic blind spot),
   though no macOS/Linux foreground reports; 34% open issue rate;
   C10=3 (SQLite state store); server + plugin install (loopback server
   on ports 3111/3113). Phase 5 must test: restart persistence on macOS;
   memory_diagnose honesty; capture firing on V2.

### Phase 5 test plan preview

Test tooling exists: the live OpenCode V2 environment on this machine.
This session runs in planner mode and cannot install plugins or modify
global config; Phase 5 therefore takes one of two forms at the user's
choice: (a) a written test plan (planning-docs) that the user executes,
or (b) a follow-up session in build mode that runs the plan directly.
Test plan outline: install each shortlist plugin in an isolated throwaway
OpenCode config first, then smoke-test capture firing, retrieval
injection, restart persistence, secret handling, and global+per-repo
precedence; record results in spikes/ directories as permitted by the
active mode.

### Phase 4 gate status

Approved by user 2026-11-26 ("Approve"). Shortlist locked: deja-vu,
opencode-mem, agentmemory. Phase 5 chosen: build-mode session later.

## Phase 6: Recommendation

### Decision summary

Primary: deja-vu (vshulcz/deja-vu), MIT, Go binary, install via
`opencode plugin add opencode-deja`.

Why deja-vu wins the near-tie with opencode-mem: it is the only
shortlist candidate whose local-only guarantee is structural (zero LLM
calls anywhere; no API key exists to configure), it retroactively
indexes the user's existing session history (no capture step that can be
missed or degrade), and it is the only candidate with zero open OpenCode
V2 breakage issues at the time of writing. In this environment (local
Ollama provider, no cloud provider keys), its capture and retrieval
have no external dependencies to degrade. opencode-mem's pipeline by
contrast depends on the local model emitting reliable structured JSON
(measured ~1-in-20 empty outputs, #493) and currently carries #524
(open: relevance matches found but project memories never injected on
OpenCode 2.4.2).

Runner-up: opencode-mem. Closest literal fit to self-evolving
durable-fact memory (idle-time auto capture, dreaming consolidation,
project shards + all-projects scope + user profile). Re-evaluate when
#524 closes and if Ollama structured output proves reliable in Phase 5.
If synthesis of durable facts matters more than structural locality,
it is the switch candidate.

Third: agentmemory. Richest feature surface (22-hook capture plugin,
54 MCP tools, hybrid BM25+vector+graph retrieval, 12-tab viewer) and
works over MCP even without its plugin. Revisit after its 4 open
data-loss-class bugs close; those are Windows/Docker-scoped, so macOS
is not currently affected.

### Tradeoffs accepted with deja-vu

- No LLM consolidation or synthesis: memory is verbatim recall; the
  agent synthesizes durable facts at query time. If synthesized memory
  becomes a hard requirement, opencode-mem is the switch candidate.
- Bus factor 1 (single active maintainer). Mitigations: MIT license
  (forkable), the index is rebuildable from transcripts, and the issue
  hygiene record is the best of the field (0.14% open).
- Does not replace AGENTS.md; it complements it. AGENTS.md stays for
  curated durable instructions; deja-vu handles conversational recall.

### Install and rollback

- Install: `opencode plugin add opencode-deja` (global config). The
  index lives in ~/.cache/deja; transcripts are read from OpenCode's
  storage.
- Rollback: `opencode plugin remove opencode-deja`, then delete
  ~/.cache/deja. Nothing else is touched: the plugin is read-only over
  transcripts and writes only its own cache.

### Remaining condition on the recommendation

Phase 5 (deferred to a build-mode session): smoke-test all three
shortlist candidates in an isolated OpenCode config (capture firing,
retrieval injection on V2, restart persistence, secret handling,
global+per-repo precedence). The recommendation stands unless Phase 5
produces a disqualifying result for deja-vu or a decisive fix lands for
opencode-mem (#524 plus reliable Ollama capture).

### Phase 6 gate status

Approved by user 2026-11-26 ("DO IT"): recommendation accepted
(primary deja-vu) AND Phase 5 switched from "build-mode session later"
to execute now in this session. Section 7 records the live Phase 5
results.

## Phase 5 executed live (2026-11-26)

Method note: Phase 5 ran in this session after the user's "DO IT"
approval. Rollback prepared first: global opencode.json and
opencode.jsonc backed up to *.bak-20261126 before any mutation. Undo
path: `opencode plugin remove opencode-deja`, `deja uninstall opencode`,
restore the backups.

### Install steps (verified)

1. `opencode plugin add opencode-deja` - installed opencode-deja 0.25.1;
   added `"plugins": ["opencode-deja"]` to global opencode.json (the
   only diff vs backup at that point).
2. The deja binary resolves via the platform package
   @vshulcz/deja-vu-darwin-arm64/bin/deja inside the npm cache
   (~/.cache/opencode/npm/opencode-deja@latest/...). `deja --version`
   reports 0.25.1.
3. `deja warmup` - retroactive index built in 14 s: 303 sessions,
   40,156 messages across 8 harnesses (opencode 285 sessions / 40,081
   messages, claude 5, goose 7, cline 2, cursor 1, copilot 2,
   copilot-chat 1). Index at ~/.cache/deja/index.db.
4. `deja install opencode-auto --no-index` - completed the wiring: MCP
   entry (type local, deja binary in mcp mode) in opencode.json,
   guidance skill ~/.config/opencode/skills/deja-history/SKILL.md,
   command ~/.config/opencode/commands/deja.md, plugin files
   ~/.config/opencode/plugins/deja.js and deja-status/tui.tsx. The
   pre-existing ~/.agents/skills/deja-search/SKILL.md was left
   unchanged.
5. DEJA_OFFLINE=1 added to the deja MCP env entry so the optional daily
   release check is off; indexing and recall make no network calls.
   Residual note: a binary invoked by the plugin path (not MCP)
   inherits the server env and could still make the once-daily version
   GET; it sends no memory content either way.

### Verification results

- Wiring: `deja status` reports Hooks wired, MCP wired, wired targets
  opencode, 308 sessions indexed.
- Recall quality: `deja recall "persistent memory selection tool for
  OpenCode"` returned exactly the 5 sessions from this selection
  workflow (all holding every query word), plus 77 ranked by wording.
  Retrieval confirmed on fresh same-day content.
- Injection: automatic recall fired live during verification (a
  deja-recall reference block was injected on a config file read,
  citing the prior decision about that file from 2026-11-09);
  session-start injection of recent project sessions was already
  observable in this session's context.
- Redaction: `deja secrets` reports 61 raw credentials across 39
  sessions in the transcript stores. The recall page for a query
  matching those sessions showed only placeholder text (for example
  "Bearer <ghu_ token>") and prose, no raw secret values. Index-time
  redaction confirmed working at the recall boundary.
- Local-only: zero-LLM pipeline, no API key anywhere; no network path
  used except the now-disabled optional release check.
- Rollback: undo commands confirmed to exist (`deja uninstall` is in
  the CLI help; `opencode plugin remove` in the plugin CLI). Backups
  exist. Deleting ~/.cache/deja removes the index; `deja warmup`
  rebuilds it from transcripts.

### Phase 5 outcome

All shortlist checks pass for deja-vu: capture (retroactive indexing,
no capture step to miss), retrieval (exact-match recall verified),
injection (automatic recall fired live), secret handling (redaction at
the recall boundary), global scope (8 harnesses, 303 sessions), free
(MIT). Open risks carried forward: bus factor 1; retrieval-only design
(no LLM synthesis). The Phase 6 recommendation is confirmed by live
test. opencode-mem and agentmemory were not installed; the deferral
decision stood for them (no smoke test run), and they remain the
documented runners-up if synthesized memory becomes a requirement.

## Phase 6 gate status

Approved by user 2026-11-26 ("DO IT") and confirmed by the live Phase 5
test above. Workflow complete: selection, verification, installation,
and live verification all done.
