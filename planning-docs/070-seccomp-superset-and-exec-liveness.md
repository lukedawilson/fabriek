# Plan 070: seccomp-superset-and-exec-liveness

> **Status: COMPLETED**

Implementation note: the code changes are committed on the branch above. The remaining work for this run is checking and reviewing the implementation, not writing it.

## Goal

Restore Docker's default seccomp coverage to the bundled `chromium-userns` profile (it currently denies 26 syscalls Docker allows, including `arch_prctl`, which kills the glibc loader on x86_64), verify containers are actually running after creation, and give agents and operators an honest AE-SBX-019 error path. The dotnet-node profile keeps the bundled profile as its default: once patched it is a name-set superset of Docker's default allow-list (a few pre-existing cap-gated names remain deliberately more restrictive than moby v28, see Design 3), and the scaffolded browser qa step needs it.

## Size

Medium: one JSON patch, one new engine helper, one error-guide row plus message rewrite, one vendored fixture, and a docs sentence. Each piece is small but they span engine, tests, and docs.

## Tech stack

Python 3.12 (engine and tests), pytest, a plain JSON seccomp profile, YAML (profile data), Markdown docs.

## Evidence

- Consumer incident: the exec container died with exit 127 at start; the user reproduced directly on a real x86_64 Linux host that fabriek's bundled `chromium-userns` seccomp profile makes `sleep infinity` print "Fatal glibc error: Cannot allocate TLS block" and exit, while Docker itself is healthy. The engine then surfaced this at first `docker exec` as AE-SBX-019 "Docker engine/VM problem" (isolation.py:1068-1074), which blamed the engine and misled the debugging.
- Mechanism: on x86_64, glibc sets the main thread TLS with `arch_prctl(ARCH_SET_FS)` at startup. `chromium-userns.json` has no `arch_prctl` in any ALLOW rule and its default action is SCMP_ACT_ERRNO with errno 38 (src/fabriek/engine/seccomp/chromium-userns.json), so the loader exits 127. On aarch64 glibc writes the `tpidr_el0` register instead (no `arch_prctl` call), and Docker Desktop on Apple Silicon emulates x86_64 without issuing the real syscall, so both local probes (arm64 and amd64) exit 0 and are blind to this; the user's x86_64 host reproduction is the authoritative probe.
- Action-aware diff of `chromium-userns.json` against moby's pinned Docker default profile (https://raw.githubusercontent.com/moby/moby/v28.0.0/profiles/seccomp/default.json, 12828 bytes, sha256 9c1025c88ccaa517b648da571961838744ea2137f176bfe6a48b21294cae9c76, byte-identical to v25.0.3, v26.1.5 and v27.1.1): 26 names Docker allows are missing from the bundled profile (acct, arch_prctl, arm_fadvise64_64, arm_sync_file_range, breakpoint, cacheflush, fchmodat2, get_mempolicy, ioperm, iopl, kcmp, modify_ldt, personality, process_madvise, process_vm_readv, process_vm_writev, riscv_flush_icache, s390_pci_mmio_read, s390_pci_mmio_write, s390_runtime_instr, set_mempolicy, set_mempolicy_home_node, set_tls, swapcontext, sync_file_range2, vhangup). The bundled profile also allows 11 names Docker does not (add_key, kexec_file_load, kexec_load, keyctl, migrate_pages, move_pages, mseal, request_key, sigpending, swapoff, swapon); these stay.
- src/fabriek/core/profiles/data/dotnet-node.yaml:6 sets `seccomp_profile: bundled:chromium-userns`, so every dotnet-node pipeline runs the profile; python.yaml and rust.yaml carry none. No seccomp reference exists in src/fabriek/engine/onboarding/ (grep), so the profile default is the only way a scaffolded pipeline gets it.
- docs/browser-sandbox.md:11-18 describes the intended design the file violates: "Docker's default seccomp profile plus an allowlist for the user-namespace syscalls Chromium's namespace sandbox needs (clone, clone3, unshare)", opt-in via `isolation.seccomp_profile: bundled:chromium-userns` (docs/browser-sandbox.md:21-23) for browser steps.
- The engine never verifies a container is alive after `docker run -d`: create_execution_container (isolation.py:860-901), _create_base_export_container (933-953) and _start_profile (1082-1114) check only the CLI exit code. A container that dies right after create surfaces later, at first exec, as AE-SBX-019 (isolation.py:1037-1080, classify_infra_failure at 233-249), and the error is sticky by design (978-980).
- AE-SBX-019 is missing from src/fabriek/engine/agent_error_guide.md (rows exist for 008, 010, 016, 018, 020 only), and tests/test_agent_error_guide.py:44-47 pins it in INTERNAL_SANDBOX_CODES, but the consumer run log shows the dev agent received AE-SBX-019 as a tool error and had no row to follow ("That code isn't in the error guide").
- Tests pinning the current behavior: tests/test_055_profiles.py:70 and tests/test_055_init.py:107 assert the dotnet-node profile's `seccomp_profile == "bundled:chromium-userns"`.

## Files

**Create**

- `tests/fixtures/seccomp/docker-default-v28.0.0.json` - vendored moby default profile (12828 bytes, sha256 above).
- `tests/fixtures/seccomp/PROVENANCE.md` - pinned URL, sha256, size, the byte-identical v25.0.3/v26.1.5/v27.1.1 note, fetch date 2026-12-01, and why v28.0.0 is the pinned contract.
- `planning-docs/070-seccomp-superset-and-exec-liveness.md` - this file.

**Modify**

- `src/fabriek/engine/seccomp/chromium-userns.json` - add the 26 missing names (Design 1).
- `src/fabriek/engine/isolation.py` - add `_require_container_running` and call it after each successful `docker run -d`; reword the AE-SBX-019 message (Designs 4 and 5).
- `src/fabriek/engine/agent_error_guide.md` - add the AE-SBX-019 row (Design 5).
- `tests/test_isolation.py` - FakeRunner script updates for the new inspect calls; new `_require_container_running` tests; new superset test (Designs 2 and 4).
- `tests/test_agent_error_guide.py` - move 019 from INTERNAL_SANDBOX_CODES to AGENT_VISIBLE_CODES (Design 5).
- `docs/browser-sandbox.md` - one sentence noting the profile is now a tested name-set superset of the pinned Docker default allow-list plus the userns delta (Design 2).

**Delete**

- None.

**Read (context only)**

- `src/fabriek/engine/seccomp/__init__.py` - bundled profile registry and resolution.
- `src/fabriek/core/config.py` - IsolationConfig.seccomp_profile (267-276).
- `src/fabriek/engine/onboarding/recipes/dotnet-node.yaml` - the scaffolded qa step (101-113) that needs the profile.
- `src/fabriek/core/profiles/data/dotnet-node.yaml` - the kept default (line 6).
- `tests/test_config.py` - existing host-path passthrough test (598-600).

## Design

### 1. Patch chromium-userns.json to a name-set superset of Docker's default allow-list

Keep the file's existing shape (defaultAction SCMP_ACT_ERRNO, defaultErrnoRet 38, archMap, the merged caps rules, the 11 extras) and add the 26 missing names exactly where moby v28.0.0 allows them. Placement of every added name was verified against the pinned fixture (default-v28.0.0.json, 12828 bytes); rules are copied verbatim and not re-derived:

- The unconditional ALLOW list gains exactly: fchmodat2 (the only one of the 26 that moby allows unconditionally).
- The existing ptrace caps rule (includes caps CAP_SYS_PTRACE) gains: kcmp, process_madvise, process_vm_readv, process_vm_writev. pidfd_getfd (moby's sixth name in that rule) is already allowed in the bundled file and stays in its current placement: moving it under CAP_SYS_PTRACE would restrict it.
- New fixture rule 1 copied verbatim: minKernel 4.8, action ALLOW, names process_vm_readv, process_vm_writev, ptrace, no caps. This matters because fabriek always runs with --cap-drop ALL, so the CAP_SYS_PTRACE rule alone never fires and the three names would stay denied where Docker's default allows them.
- New caps rules copied verbatim: acct with CAP_SYS_PACCT; iopl and ioperm with CAP_SYS_RAWIO; get_mempolicy, mbind, set_mempolicy, set_mempolicy_home_node with CAP_SYS_NICE (mbind is already allowed elsewhere in the bundled file; copying the rule verbatim is harmless, allow is a union); vhangup with CAP_SYS_TTY_CONFIG.
- New arch rules copied verbatim: arch_prctl (arches amd64+x32, NO args); modify_ldt (arches amd64+x32+x86, no caps); personality (FIVE arg-gated rules, arg0 equal to 0, 8, 131072, 131080 and 4294967295, no arches); swapcontext and sync_file_range2 (arches ppc64le); set_tls, breakpoint, cacheflush, arm_fadvise64_64, arm_sync_file_range, sync_file_range2 (arches arm, arm64; sync_file_range2 therefore appears in two fixture rules and both are copied); riscv_flush_icache (arches riscv64); s390_pci_mmio_read, s390_pci_mmio_write, s390_runtime_instr (arches s390, s390x).
- io_uring_enter, io_uring_register and io_uring_setup are deliberately NOT added: moby dropped them from the default in v25+ (the kernel gates io_uring behind CAP_SYS_ADMIN now).
- The vendored fixture is the source of truth for every added rule's exact args/includes/arches: the implementing agent copies rules from it verbatim and does not re-derive them. Copied rules keep moby's exact JSON key set: no args, comment, or excludes keys are added and nothing is normalized to the bundled file's style, so the Design 2 rule-identity assertion compares equal.

Rejected alternatives:

- Full regeneration from moby v28 default: relitigates the 023 hardening choices (errno 38 vs moby's 1, the merged caps rules, the extras) and produces a far larger diff for the same fix.
- Pinning moby v24.0.9 as the superset base: older baseline; it still allows io_uring_*, which would force re-adding names against Docker's current direction.

### 2. Superset regression test with the vendored fixture

Vendor tests/fixtures/seccomp/docker-default-v28.0.0.json with PROVENANCE.md. Add one test to TestBundledSeccompProfile: parse both JSON files, collect every ALLOW-rule name from each (SCMP_ACT_ALLOW rules regardless of args/includes), and assert every fixture name appears in the bundled profile's allow set. This is the regression test that would have caught the bug: it fails against the current file (26 names missing) and passes after Design 1. The existing contract tests stay green, with two extensions: (a) a rule-identity assertion that the patched profile contains a rule identical to fixture rule 1 (minKernel 4.8: process_vm_readv, process_vm_writev, ptrace), so the no-caps path is preserved; the copied rule keeps moby's exact key set (no args/comment/excludes keys, no style normalization), which is what makes dict identity hold; (b) test_privileged_syscalls_stay_gated (tests/test_isolation.py:875-878) gains the 25 gated names from Design 1 (acct, iopl, ioperm, kcmp, process_madvise, process_vm_readv, process_vm_writev, arch_prctl, modify_ldt, personality, swapcontext, set_tls, breakpoint, cacheflush, arm_fadvise64_64, arm_sync_file_range, sync_file_range2, riscv_flush_icache, s390_pci_mmio_read, s390_pci_mmio_write, s390_runtime_instr, get_mempolicy, set_mempolicy, set_mempolicy_home_node, vhangup), so an accidental unconditional addition of any gated name fails. mbind is deliberately not in that set: the bundled file already allows it unconditionally. The defaultAction ERRNO and clone/clone3/unshare unconditional assertions stay unchanged.

Rejected alternatives:

- Hardcoding the 26 names in the test: rots when moby ships a new profile; the fixture diff is the living contract.
- Live x86_64 container probes in the test gate: not reproducible on this arm64 Docker Desktop host (see Evidence); the JSON shape is the stable contract.

### 3. Keep the dotnet-node seccomp default

src/fabriek/core/profiles/data/dotnet-node.yaml keeps `seccomp_profile: bundled:chromium-userns` (line 6); tests/test_055_profiles.py:70 and tests/test_055_init.py:107 stay unchanged. Three facts settle this: (a) seccomp_profile is pipeline-level only, resolved once per run (isolation.py:1798-1803) and passed to the single DockerBackend (1846, 1877-1880); no per-step seccomp field exists anywhere, so removing the default leaves no way to opt a single step in; (b) the scaffolded dotnet-node pipeline hardcodes a browser qa step (recipes/dotnet-node.yaml:101-113, egress class browser, PLAYWRIGHT_BROWSERS_PATH) whose Chromium needs the profile under the always-on --cap-drop ALL (docs/browser-sandbox.md:11-18); (c) after Design 1 the profile is a name-set superset of Docker's default allow-list, so blanket application is harmless for every step that runs under Docker's default today; the exception is a pre-existing, deliberate restriction: the 023 hardening gates mknod, mknodat, name_to_handle_at and open_by_handle_at on capabilities (CAP_MKNOD, CAP_SYS_ADMIN) where moby v28 allows them more widely, so under the always-on --cap-drop ALL those four stay denied where Docker's default allows them. That predates this unit and is not a regression. The incident was the broken file, not the blanket application; this unit fixes the file.

Rejected alternatives:

- Removing the default: breaks the scaffolded browser qa step on x86_64 with no opt-in path, and the test flips assert nothing about qa.
- Adding a per-step seccomp field so the qa step can opt in alone: a much larger config+engine unit, not needed once the profile is a harmless superset.
- Deleting the profile entirely: browser QA still needs the userns delta; docs/browser-sandbox.md documents it.

### 4. Verify containers are alive after create

Add a private helper on the isolation backend, `_require_container_running(name)`, modeled on the existing _proxy_alive pattern (isolation.py:1232-1237): run `docker inspect -f {{.State.Running}} <name>` via self._runner, and when the inspect fails or does not return "true", raise SandboxError("AE-SBX-010: container run failed: container <name> is not running after create (<inspect stderr or stdout tail>)"). Call it after every successful `docker run -d`:

- create_execution_container, legacy base branch (874-884) and network branch (887-901),
- _create_base_export_container (944-949), before the baseline snapshot,
- _start_profile (after its docker run -d succeeds, 1096-1114).

This converts the failure mode the consumer saw (dead-at-birth container surfacing later as a misleading AE-SBX-019 at first exec) into an immediate AE-SBX-010 at create naming the container and its real state. On liveness failure the caller first runs `docker rm -f <name>` on the just-created container (mirroring the net-branch reclaim at isolation.py:896) so a dead container is never left behind, then raises. In _start_profile's networked case the egress proxy is created before the exec container (isolation.py:1091-1095); when the liveness check on that exec container fails, the caller also reclaims the proxy with self._rm_container(proxy_name), mirroring the existing docker-run-failure path (1107-1108), so a dead profile container never leaks a running proxy for the run's lifetime. The existing net-container reclaim on failure (896) stays.

Consequence for tests: tests/test_isolation.py's FakeRunner (41-55) is scripted (one popped response per call, default ok()), and many tests assert exact call sequences and counts. Every test that scripts a successful docker run -d needs one more scripted response (ok() with stdout "true") for the inspect call, with any call-count asserts adjusted. The affected tests: the base-export create path at 449 and the legacy create path at 475-476; the startup sandbox scripts at 695-701, 784-789 and 812-817; and the _start_profile-driven surface: TestUnit5RuntimeEnforcement's test_profile_container_mounts_and_proxy_env (script 1066-1068), test_proxy_death_fails_closed (1132-1134) and test_proxy_dial_rewrites_reach_the_payload (1182-1184); the nine FakeRunner(ok("cid"), ok("")) pool/sync-back tests at 1211, 1243, 1278, 1315, 1342, 1384, 1421, 1465 and 1501; test_startup_materialises_gitfree_export (1045); TestDeclaredCachesAndSyncExcludes._startup (1548) and its consumers (1554, 1579); TestNetworkEgressEnforcement.test_close_removes_network_and_proxy_and_merges_events (1899-1901); and TestRegisterBeforeCreate.test_legacy_network_entry_exists_when_create_fails (2028). Special cases: in the networked tests (1134, 1184, 1901) the trailing ok("true") is today the _proxy_alive response, so the new inspect response is inserted before it and _proxy_alive keeps its own; in 2028 the base ok("cid") succeeds, so without the new inspect response the scripted fail(125) would be consumed by the inspect and the test would raise AE-SBX-010 instead of the asserted AE-SBX-013. (The docker rm filter assert at 706-707 is unaffected: the new inspect call adds no rm.) The implementing agent updates only the affected tests; no pure helper changes behavior.

Rejected alternatives:

- Polling or recreating dead containers: the caller already retries create failures once; a dead-after-create container is an infra signal, not a transient.
- Removing the sticky infra error: deliberate design (one proven infra failure stops the step); out of scope here.

### 5. AE-SBX-019: guide row and honest message

(a) tests/test_agent_error_guide.py: move AE-SBX-019 from INTERNAL_SANDBOX_CODES (46-47) to AGENT_VISIBLE_CODES (44-45) and update the comment; the consumer run log shows the dev agent received AE-SBX-019 as a tool error and had no row to follow. AE-SBX-012 stays internal (recorded in Decisions).

(b) src/fabriek/engine/agent_error_guide.md gains a row mirroring the 010 row: "The sandbox's execution container could not run the command: the Docker engine reported a daemon-side error. The command is not the problem: retry once; if it persists, mention the code in your final response and stop." The existing test that every visible code has exactly one row then covers it.

(c) isolation.py:1068-1074 reworded: include the container name (available in _exec), remove the Docker Desktop wording, and direct the operator at the container and engine state: "Check the Docker engine health on the host (docker inspect <container>, docker info, docker system df) (docs/setup.md, section 5)."

Rejected alternatives:

- Adding the guide row without changing the visibility sets: the pairing tests in test_agent_error_guide.py fail.
- Treating 019 as internal only: the agent demonstrably sees the error, so the guide must cover it.

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (error-code members whose only readers were the removed path, call sites passing an always-null parameter, import-time registrations the removed feature no longer reaches, tests, docs, qa fixtures, and scripts referencing it). This list is a floor, not the set.

- No code symbols are removed: the seccomp machinery (src/fabriek/engine/seccomp/), resolve_seccomp_profile, the bundled profile, and the dotnet-node default all stay. The only removal is the 019 membership in the internal test set, enumerated in the Files and Design sections above. The sweep is expected to find nothing further in code, tests, or scripts.

## Assumptions

**Verified:**

- The 26-name gap and the 11 extras: computed action-aware diff of src/fabriek/engine/seccomp/chromium-userns.json against the pinned fixture (fetched 2026-12-01) plus a direct read of both files.
- The x86_64 loader failure: glibc sets TLS via arch_prctl(ARCH_SET_FS) on x86_64; the user reproduced "Fatal glibc error: Cannot allocate TLS block" with the bundled profile and exit 127 on a real x86_64 host; local arm64 and emulated amd64 probes both exit 0 because neither issues the syscall.
- dotnet-node.yaml:6 is the only default-on path for the profile: grep finds no seccomp references in src/fabriek/engine/onboarding/, python.yaml or rust.yaml.
- The engine never verifies container state after docker run -d: read of isolation.py 860-901, 933-953, 1082-1114.
- seccomp_profile is pipeline-level only (resolved once per run at isolation.py:1798-1803, passed to the single DockerBackend at 1846 and 1877-1880); no per-step seccomp field exists (grep).
- FakeRunner scripts will need updating: tests/test_isolation.py:41-55 plus the count asserts listed in Design 4.
- The guide pairing tests pin the two code sets: tests/test_agent_error_guide.py:44-47.

**Unverified:**

- Whether moby v29 changes the default profile again. Not verifiable now; the vendored fixture pins v28.0.0 as the contract, and a future rebase is a separate unit. Accepted.
- The exact args/includes/arches values of the copied rules are transcribed verbatim at implementation time from the vendored fixture; their placement (rule by rule) is quoted in Design 1, but the raw JSON is not reproduced in this plan. Resolved by Design 1's copy-verbatim rule.

## Tests

- New: TestBundledSeccompProfile superset test against tests/fixtures/seccomp/docker-default-v28.0.0.json (fails pre-patch, green post-patch), plus the rule-identity assertion for fixture rule 1 (Design 2).
- New: _require_container_running tests via FakeRunner scripts: inspect returns "true" (no error), inspect returns "false" (AE-SBX-010 naming the container, with the docker rm -f reclaim scripted), inspect command fails (AE-SBX-010).
- Updated: create-path tests in test_isolation.py whose FakeRunner scripts gain the inspect response and whose call-count asserts change.
- Updated: tests/test_agent_error_guide.py sets move 019 to visible; the existing row and parity tests cover the new row.
- Kept green unchanged: tests/test_055_profiles.py:70 and tests/test_055_init.py:107 (dotnet-node default keeps the profile); the TestBundledSeccompProfile defaultAction ERRNO and userns-trio unconditional assertions; TestResolveSeccompProfile; test_config.py:598-600.
- Kept green with extension: test_privileged_syscalls_stay_gated gains the 25 gated names (Design 2).

## Verification plan

- `pytest tests/ -m "not docker and not integration" --ignore=tests/smoke` (the repo's own gate, from plan 069).
- TDD red check: run the new superset test against the current JSON first and confirm it fails with the 26 missing names, then patch and confirm green.
- `pytest tests/test_isolation.py -q` green after the FakeRunner script updates.
- ASCII gate: LC_ALL=C grep for non-ASCII bytes in every changed file; tests/test_repo_ascii.py; the pre-commit em-dash hook.
- Manual sanity (arm64 only): `docker run --rm --security-opt seccomp=<patched json> python:3.12-slim true` exits 0 on this host. The x86_64 proof is the shape test plus the consumer's host reproduction.

## Out of scope

- The ca_bundle TLS-inspection design (direction never chosen).
- Consumer repo edits: dropping its downloaded default.json workaround is a consumer-side follow-up once this lands.
- AE-SBX-012 guide treatment.
- Retry or recreate of dead containers.
- Rebasing the pinned fixture onto moby v29 or later.
- K8s / cloud-native direction work (plan 068).

## Sequencing

Independent unit; no other plan depends on it and it blocks nothing. Implemented in the fabriek repo itself under the repo's default user-driven mode (AGENTS.md): TDD red, green, refactor, no code written without the user's go-ahead. No tooling-path deliverables: src/ and tests/ are loop-committed paths, not tooling paths, so no human-commit note is needed (planning-docs/README.md).

## Decisions (recorded ready)

1. Surgical patch to chromium-userns.json, not regeneration; moby v28.0.0 pinned as the superset reference; io_uring_* not re-added.
2. Superset property test against a vendored fixture under tests/fixtures/seccomp/ with PROVENANCE.md.
3. The dotnet-node profile keeps `seccomp_profile: bundled:chromium-userns`; seccomp stays pipeline-level (no per-step field), and once the file is a name-set superset of Docker's default allow-list the blanket application is harmless (four pre-existing cap-gated names remain deliberately more restrictive than moby v28) and the scaffolded browser qa step keeps working.
4. Post-create liveness check with a new _require_container_running helper; AE-SBX-010 on failure.
5. AE-SBX-019 becomes agent-visible with a guide row; its engine message names the container and drops the Docker Desktop wording. AE-SBX-012 stays internal.
6. All tests pinning the old behavior are updated in the same unit; the repo's pytest gate and ASCII gate run at the end.

## Review findings (recorded ready)

Round 1, agent 1 (structure and coverage): no Critical, no Important. Three Minor findings, all fixed inline: (1) the dead-code sweep claim now scopes "nothing further" to code/tests/scripts and names the archival docs that keep the old default; (2) the superset test coverage now extends test_privileged_syscalls_stay_gated with the new caps-gated and arch-gated names, so an accidental unconditional addition of a gated name fails; (3) the config.py citation corrected to 267-276. Agent 1 confirmed all naming references resolve against the tree.

Round 1, agent 2 (assumptions and blind spots): two Critical, one Important, two Minor. Critical 1: Design 3 would break the scaffolded browser qa step: seccomp_profile is pipeline-level only (isolation.py:1798-1803, 1846, 1877-1880), no per-step field exists, and recipes/dotnet-node.yaml:101-113 hardcodes a Chromium qa step that needs the profile under --cap-drop ALL. Fixed: Design 3 now keeps the dotnet-node default; tests/test_055_profiles.py:70 and tests/test_055_init.py:107 stay unchanged. Critical 2: the Design 1 bullets mis-categorized the 26 names; verified against the fixture and rewritten to the exact rule placements (fchmodat2 is the only unconditional addition; personality is five arg-gated rules; arch_prctl has arches and no args; sync_file_range2 appears in two rules, both copied; the s390/riscv/arm/ppc64le arch rules as listed). Fixed in Design 1. Important 3: fixture rule 1 (minKernel 4.8: process_vm_readv, process_vm_writev, ptrace, no caps) was omitted; without it the three names stay denied under fabriek's always-on --cap-drop ALL. Fixed: rule copied verbatim, and the superset test gains a rule-identity assertion. Minor 4 (arch_prctl args wording) and Minor 5 (reclaim placement in Design 4) fixed inline. Re-review (round 2) launched.

Round 2, agent 1 (structure and coverage): no Critical, no Important, zero findings. Confirmed every naming reference resolves against the tree: the 26-name gap and the 11 extras in chromium-userns.json, the fixture rule placements, all isolation.py line refs, the test file refs, and that tests/fixtures/ contains only unit12/ (the seccomp/ create is new).

Round 2, agent 2 (assumptions and blind spots): no Critical; two Important, two Minor. Important 1: "strict superset" overstates the guarantee: mknod, mknodat, name_to_handle_at and open_by_handle_at are more restrictive in the bundled profile than in moby v28 (023 hardening, not a regression), and the names-only test cannot catch it. Fixed: Goal, the Design 1 heading, Design 3(c), Decision 3 and the Files docs line now say "name-set superset of Docker's default allow-list", and Design 3(c) names the four pre-existing restrictions. Important 2: Design 4's reclaim was incomplete for _start_profile's networked case: the egress proxy is created before the exec container (isolation.py:1091-1095), so a liveness failure would leak a running proxy; the existing docker-run-failure path (1107-1108) reclaims it. Fixed: Design 4 now reclaims proxy_name via self._rm_container on liveness failure. Minor 3: the affected-test enumeration was incomplete and one entry mislabeled (706-707 is a docker rm filter assert and does not change). Fixed: enumeration corrected to create paths 449 and 475-476, count asserts 413-414, 452-465, 482, 493, 619-626, 733, 754-757, startup scripts 695-701, 784-789, 812-817, with 706-707 noted unaffected. Minor 4: the rule-identity assertion breaks if a copied rule is normalized to the bundled file's key style. Fixed: Designs 1 and 2 now require moby's exact key set (no args/comment/excludes keys). Re-review (round 3, final) launched.

Round 3, agent 1 (structure and coverage): no Critical; one Important, one Minor. Important: Design 4's "Consequence for tests" enumeration omits the _start_profile-driven test surface, which Design 4 itself names as an insertion point (isolation.py:1096-1114) and which breaks when the inspect call lands. Omitted tests that script a successful `docker run -d` and need one more scripted response: TestUnit5RuntimeEnforcement's test_profile_container_mounts_and_proxy_env (script 1066-1068), test_proxy_death_fails_closed (1132-1134), test_proxy_dial_rewrites_reach_the_payload (1182-1184), the nine FakeRunner(ok("cid"), ok("")) pool/sync-back tests at 1211, 1243, 1278, 1315, 1342, 1384, 1421, 1465, 1501; test_startup_materialises_gitfree_export (1045); TestDeclaredCachesAndSyncExcludes._startup (1548) and its consumers (1554, 1579); TestNetworkEgressEnforcement.test_close_removes_network_and_proxy_and_merges_events (1899-1901); TestRegisterBeforeCreate.test_legacy_network_entry_exists_when_create_fails (2028), whose base ok("cid") succeeds so the new inspect would consume the fail(125) entry and raise AE-SBX-010 instead of the asserted AE-SBX-013. In the networked cases (1134, 1184, 1901) the trailing ok("true") is today the _proxy_alive response; the new inspect consumes it and _proxy_alive then reads the wrong entry, failing as AE-SBX-018. Minor: the enumeration is over-inclusive at 413-414 (ensure_image only), 619-626 (TestClose), and 733 (empty runner, TypeError before any docker call); over-inclusion is harmless. Everything else verified: all naming references resolve, the 25-name gated set equals the 26-name gap minus fchmodat2, removal surface complete, every decision maps to Files + Verification + Tests, the gate command matches plan 069's. Fixed after hand-over at the user's direction: the Design 4 Consequence-for-tests paragraph now enumerates the _start_profile-driven tests and their special cases, and the three over-inclusive lines (413-414, 619-626, 733) were dropped.

Round 3, agent 2 (assumptions and blind spots): no Critical; one Important. Important: the same omission, with the consequence that the pytest gate would fail on roughly 14 tests the plan does not enumerate, several requiring re-derived positional asserts; the code change itself is verified correctly specified. Everything else checked out: the 26-name gap and 11 extras match a live diff against the pinned moby v28.0.0 file; the fixture hash and size are exact (12828 bytes, sha256 9c1025c88ccaa517b648da571961838744ea2137f176bfe6a48b21294cae9c76); Design 1's rule placements are all correct (fchmodat2 the only unconditional addition, personality five arg-gated rules, arch_prctl arches-only, sync_file_range2 in both arch rules, fixture rule 1 minKernel 4.8 over process_vm_readv/process_vm_writev/ptrace, io_uring_* absent); Design 2(b) is internally consistent (a minKernel or caps rule is not "unconditional", so the three names stay out of the privileged disjoint set); Design 3's pipeline-level claim verified (seccomp_profile only on IsolationConfig/ProfileData); Design 5 keeps both guide-pairing tests green (019 is raised in _exec, so it is in _agent_path_error_codes()). Fixed after hand-over at the user's direction: see the round-3 agent-1 note.

