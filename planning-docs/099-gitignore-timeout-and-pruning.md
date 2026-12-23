# Gitignore timeout and directory pruning - Plan

> **Status: APPROVED**

**Goal:** Make the host-side gitignore resolver prune ignored directories before scanning their contents, raise the `git check-ignore` timeout from 60 to 300 seconds, and cap git failure diagnostics at 512 characters.

**Size:** Small, one resolver function plus focused tests and docstring/comment updates; no API, config, or policy-shape change.

**Tech stack:** Python 3.12 standard library, existing `CommandRunner` seam, pytest with real temporary git repositories. Backend rules from `coding-standards-ddd.yaml` apply.

## Evidence

- `src/fabriek/core/execution/gitignore.py:50-60` collects every file and directory under `walk_root` with `os.walk` and never prunes; `:70-73` sends all candidates in one `git check-ignore --stdin -z` call with `timeout=60`; `:74-78` embeds unbounded `res.stderr.strip() or res.stdout.strip()` in `SandboxError`.
- On timeout, `src/fabriek/core/execution/command.py:34-35` returns `exit_code=None` with partial output. Probed with project Python 3.12.13: `subprocess.run(..., text=True, timeout=...)` raises `TimeoutExpired` with `stdout` as `bytes`, so the returned `CmdResult.stdout` can be bytes despite its annotation.
- Callers are `src/fabriek/backends/docker/backend.py:1144-1145` (export `walk_root` at sync-back), `:1659` (startup workspace), and `src/fabriek/core/workspace_policy.py:120`. Consumers already accept directory prefixes: `src/fabriek/backends/docker/sync_back.py:70-81` (`_is_ignored` checks every ancestor), `src/fabriek/backends/docker/step_workspace.py:82,91`, and `src/fabriek/core/workspace_policy.py:28-45` (`_collapse_ignored`).
- Probed with git 2.54.0: for an external `walk_root` absent from the repo, plain `git check-ignore` cannot tell a non-existent path is a directory (`src/__pycache__` does not match `__pycache__/`). Appending `/` alone is also unsound: `foo/*/`, `foo/**/`, and `build/**/` match the slash form of their parent directory while leaving sibling files unignored, and `build/*` matches `build/` as well. A synthetic immediate-child sentinel query distinguishes content coverage: it does not match for parent `foo` under `foo/*/` or `build` under `build/**/`, it matches for `foo/bar` and `build/sub`, and it matches for `__pycache__/`. The sentinel query alone is also unsafe: for a directory containing a tracked file under `build/`, `build` and `build/` return no match while `build/__fabriek_probe__` matches, so both directory queries must agree. `-v -n --stdin -z` exposes the matched pattern per input, including negated patterns; directory paths with tracked descendants return no match in both plain and slash forms. Directory symlinks queried with a trailing slash make git exit 128 (`pathspec ... is beyond a symbolic link`); plain queries succeed.
- Existing tests pin the old contract: `tests/test_core_gitignore.py:76-77,92` assert descendants; `:104-125` asserts one batched git subprocess; `:95-102` pins the root-level tracked-file exception. `tests/test_workspace_policy.py:105-122` asserts only the `node_modules` prefix and bounded policy size; `:245-247` covers independent paths only.

## Files

**Create:** none.

**Modify:**

- `src/fabriek/core/execution/gitignore.py` (breadth-first level walk, verbose plain/slash/sentinel lookups for real directories, pruning, bytes-safe bounded diagnostics, timeout 300, docstrings).
- `src/fabriek/core/workspace_policy.py` (`_collapse_ignored` docstring only; no functional change).
- `src/fabriek/backends/docker/backend.py` (comment at `:1657-1658` only, replacing the one-call wording with per-level batching).
- `tests/test_core_gitignore.py` (update expectations and call-shape test; add pruning, trailing-wildcard, external walk_root, tracked-file, negation, symlink, late failure, timeout, and bounded-error regressions).
- `tests/test_workspace_policy.py` (add direct `_collapse_ignored` descendant-collapse assertion).

**Delete:** none.

**Read (context only):**

- `src/fabriek/core/execution/command.py` (timeout result shape and bytes behavior).
- `src/fabriek/backends/docker/sync_back.py`, `step_workspace.py`, and `backend.py` (ignored-set consumers and call sites).
- `planning-docs/052-per-run-step-boundary-setup.md` and `planning-docs/092-workspace-policy-core-prerequisites.md` (historical resolver contract).

## Design

1. **Walk breadth-first by directory level with verbose records.** Start a frontier at `walk_root` with relative posix prefixes. For each non-empty level send one `git -C repo check-ignore -v -n --stdin -z` call containing plain relative paths for every entry; for real directories only (determined with `is_dir(follow_symlinks=False)`), also send `dir/` and the synthetic immediate-child sentinel `dir/__fabriek_probe__`. Parse the NUL-separated four-field records (`source`, `line`, `pattern`, `path`); a query is ignored only when its final pattern is non-empty and does not start with `!`. Skip `.git` directories as today and do not follow directory symlinks. Symlinks, including symlinks to directories, receive only the plain query and never slash or sentinel queries, avoiding git's exit 128 "beyond a symbolic link" failure. This keeps rules read from the repo worktree, including repository `.gitignore`, `.git/info/exclude`, and global excludes.
2. **Prune only confirmed ignored directories.** A real directory is pruned when its plain query is ignored, or when both its slash query and its sentinel query are ignored and both matched patterns end with `/`. The plain branch covers directories ignored by non-slash patterns. The paired slash-plus-sentinel check is required: slash alone misclassifies parent `foo` under `foo/*/` and `build` under `build/**/` even though sibling files are not ignored, while sentinel alone misclassifies a directory with tracked descendants because the directory and slash queries are suppressed by git's index-aware check. Content wildcards whose directory query does not satisfy either branch are descended; files and subdirectories are then checked normally. Ignored directories are recorded as roots without a trailing slash and never descended into or scanned.
3. **Preserve path, repository, and output semantics.** Candidates remain relative to `walk_root`; rules come from `git -C repo`. Output paths keep backslash-to-slash and trailing-slash normalization. Empty first-level candidates still return an empty set before repo detection or git. For non-empty candidates, call `_repo_root(repo)` once before the first git call; `strict=True` raises the existing non-repository error, `strict=False` returns empty without git, and a detected `.git` with missing git or a failing check-ignore still raises in both modes. Exit codes 0 and 1 are success at each level; any other code at any level raises `SandboxError` and discards already-collected roots rather than returning a partial set.
4. **Bound timeout and diagnostics, including bytes.** Call every git invocation with `timeout=300`. On failure, take `res.stderr` or fallback `res.stdout` as today, decode bytes as UTF-8 with replacement (Python 3.12 timeout results can carry bytes; invalid UTF-8 bytes become U+FFFD without raising), replace NUL separators with spaces, strip, and cap the diagnostic detail at 512 characters total, appending `...` when truncated (at most 509 source characters plus `...`). Keep the existing `git check-ignore failed ... (git said: ...)` prefix and the same failure path for `exit_code=None`.
5. **Update docstrings and the stale call-site comment.** The resolver docstrings state one git call per directory level, verbose pattern records, directory sentinel queries, and ignored directory roots without descendant walks. `workspace_policy._collapse_ignored` says the resolver now returns directory roots and that collapsing descendants remains a defensive bound for direct callers; behavior and serialized policy stay unchanged. The comment at `src/fabriek/backends/docker/backend.py:1657-1658` drops "once, batched over stdin" and describes per-level batching. Historical plans 052 and 092 are not rewritten.
6. **Rejected alternatives.** Full-tree scan with a longer timeout still reads huge ignored trees. Trailing-slash-only pruning hides `build/*` negation exceptions and misclassifies `foo/*/` and `build/**/` parents. Sentinel-only pruning misclassifies directories containing tracked files. `git status --ignored` or `git ls-files` collapses parent directories, includes nonignored status output, or reads ignore files from the export worktree rather than the repo. Streaming git or per-directory invocation adds process lifecycle or excessive spawns. Host-side `.gitignore` parsing duplicates git semantics and misses info/global excludes.

## Concurrency model

Concurrency: none - the resolver runs synchronously in one caller and invokes `git check-ignore` sequentially, once per directory level. Each git call is read-only, there is no shared mutable state, lock, lease, background worker, or parallel call, and the timeout change only adjusts one synchronous subprocess wait and routes a timeout to the existing error path.

## Assumptions

- Verified: current scan, single-call payload, timeout 60, and unbounded diagnostics are at `src/fabriek/core/execution/gitignore.py:50-78`; timeout returns partial output with `exit_code=None` at `command.py:34-35`.
- Verified: `TimeoutExpired.stdout` is bytes on Python 3.12.13 even with `text=True` (local probe).
- Verified: ignored-file and directory-prefix entries are supported by `_is_ignored` (`src/fabriek/backends/docker/sync_back.py:70-81`), `src/fabriek/backends/docker/step_workspace.py:82,91`, and `_collapse_ignored` (`src/fabriek/core/workspace_policy.py:28-45`).
- Verified by git 2.54.0 probes in temporary repositories: plain/slash/sentinel lookup behavior; `foo/*/` and `build/**/` parent false positives under slash-only matching; sentinel rejection for those parents and sentinel acceptance for ignored child directories; tracked-child suppression of both plain and slash directory queries; negation records (`!build/keep.txt`); and exit 128 for trailing-slash queries on directory symlinks.
- Unverified: none.

## Tests

**`tests/test_core_gitignore.py`:**

- Update `test_reports_gitignored_paths`: add an ignored `*.log` with fixture file `src/debug.log`; assert ignored roots `src/__pycache__` and `.hypothesis`, ignored file `src/debug.log`, and absence of descendants, `src/mod.py`, and `.git`.
- Update `test_walk_root_checks_export_not_repo`: keep the export fixture without its own `.gitignore` to prove repo rules apply; assert `src/__pycache__` is returned and its descendant is absent, with `src/mod.py` absent.
- Replace `test_single_batched_git_subprocess` with a per-level batching test using scripted verbose output: assert one call per non-empty level, argv includes `check-ignore -v -n --stdin -z`, `timeout=300` on every call, root payload includes plain paths for files and directories plus slash and sentinel forms for real directories, ignored-directory descendants are absent from all payloads, symlinks receive plain only, next payload contains only the unmatched level, and results include directory roots and file paths.
- Add a trailing-wildcard regression for `.gitignore` `foo/*/` and `build/**/`: workspace contains `foo/other.txt`, `foo/bar/x.txt`, `build/keep.txt`, and `build/sub/y.txt`; assert `foo`, `foo/other.txt`, `build`, and `build/keep.txt` are not ignored, while ignored child roots `foo/bar` and `build/sub` are returned with descendants absent. Run the same assertions for an export `walk_root` without its own `.gitignore`.
- Add an external-`walk_root` negation regression: repo `.gitignore` `build/*` plus `!build/keep.txt`; export contains both files and no `.gitignore`; assert `build` and `build/keep.txt` are not ignored while `build/drop.txt` is ignored.
- Add a tracked-file regression for both direct workspace and export `walk_root`: `.gitignore` `build/`, force-added `build/keep.txt`, untracked `build/other.txt`; assert `build` and `build/keep.txt` are not ignored and `build/other.txt` is ignored. Keep the existing root-level tracked-file test.
- Add a symlink test (skip when symlink creation is unsupported): a directory symlink pointing at a sibling with an ignored file, plus a dangling symlink, in a workspace whose paths exist in the repo; assert the resolver succeeds without git exit 128, sends plain queries only for symlinks (no slash or sentinel forms), returns no ignored path reached through the symlink, and terminates.
- Add a later-level failure test: script a successful first level followed by a non-0/1 failure on the second level; assert the resolver raises `SandboxError` matching `git check-ignore failed` and discards already-collected roots instead of returning a partial ignored set. Also assert an exit-1 level with only empty verbose records is treated as success.
- Add bounded-diagnostic tests: one long string stderr failure; one fake-runner failure returning invalid UTF-8 bytes and NUL separators, asserting U+FFFD replacement text, no `UnicodeDecodeError`, and no NULs; one real `SubprocessRunner` timeout result producing bytes partial stdout with NUL separators, passed through the fake runner seam; assert the `git check-ignore failed` prefix, detail length at most 512 including `...`, absence of a tail sentinel, and no `TypeError`.
- Existing repository-detection and nested-workspace tests remain unchanged and must pass.

**`tests/test_workspace_policy.py`:**

- Add a direct `_collapse_ignored` test: a directory root plus descendants collapses to the sorted directory root, proving the defensive docstring contract independently of the pruned resolver output.
- Existing policy JSON, ignored-tree, failing-scan, and wildcard tests remain unchanged.

## Verification plan

1. Run `uv run --frozen --extra dev python -m pytest -q tests/test_core_gitignore.py tests/test_workspace_policy.py`.
2. Run `uv run --frozen --extra dev python -m pytest -q -m "not docker"`.
3. Run `uv run --frozen --extra dev python -m pytest -q tests/test_repo_ascii.py`.
4. Run `git diff --check` and confirm every edited file is limited to the Files list; confirm the policy test still serializes `node_modules` without descendants under 4000 bytes.

## Out of scope

- Changing `command.py`, runner timeout plumbing, error types, or adding a timeout-specific exception.
- Changing policy JSON fields, `_collapse_ignored` behavior, or workspace-policy exclusions.
- Returning a parent directory as a single root when its only match is a non-slash content wildcard (for example `build` under `build/*` or `build/**`); the walk descends and returns ignored children individually.
- Fixing nested-workspace path-prefix semantics or changing `walk_root` path resolution.
- Using `git status`, `git ls-files`, export worktree overrides, streaming git, parallel scans, or an overall scan deadline.
- Editing historical planning documents 052 or 092.

## Sequencing

Standalone small unit with no prerequisite plan or dependency. Implement directly in this repository in TDD order (failing tests first, then resolver changes, then docstrings), with no fabriek plan trigger file required. Run the focused tests before the full non-docker suite.

## Decisions (recorded ready)

1. `resolve_ignored_paths` returns ignored directory roots rather than descendants and walks breadth-first with one `git check-ignore -v -n --stdin -z` call per non-empty directory level; every entry gets a plain query and real directories also get `dir/` and `dir/__fabriek_probe__` sentinel queries.
2. A real directory is pruned only when its plain query is ignored, or when both its slash query and sentinel query are ignored with final non-negated patterns ending in `/`; this preserves tracked descendants and excludes `foo/*/`, `foo/**/`, and `build/**/` parent false positives.
3. Ignored directories are not descended into; `.git` directories are skipped and symlinks are not followed, receive plain queries only, and never get trailing-slash queries that trigger git's beyond-a-symbolic-link failure. A non-0/1 exit at any level raises and no partial ignored set is returned.
4. Repository detection, strict/non-strict behavior, empty-workspace early return, nested-workspace rules, and `walk_root` rule-source semantics are unchanged.
5. Each git call has a 300 second timeout; there is no overall scan deadline.
6. Failure detail is capped at 512 characters including trailing `...` when truncated, NULs become spaces, bytes are decoded with replacement, and existing prefix and stderr-before-stdout precedence remain; timeouts use the same bounded path.
7. `workspace_policy.py` changes only the `_collapse_ignored` docstring; serialized policy output and collapsing behavior are unchanged.
8. Historical plans 052 and 092 are not edited; this plan records the new resolver contract.
9. TLA+ is N/A because the unit adds no concurrency or shared state.

## Review findings (recorded ready)

- Concurrency: no shared mutable state; TLA+: N/A with the evidence above.
- Round 1, Critical (assumptions): external `walk_root` plain paths cannot detect directory patterns, while naive trailing-slash matching hides `build/*` exceptions. Applied: verbose dual lookup and pattern-ending-slash pruning rule; added external probing evidence and tests.
- Round 1, Important (assumptions): Python 3.12 timeout results can carry bytes. Applied: bytes decoding in the diagnostic helper and a real `SubprocessRunner` timeout regression.
- Round 1, Important (structure): symlink non-descent had no test. Applied: added the symlink regression with platform skip.
- Round 1, Important (structure): `_collapse_ignored` defensive descendant collapse was no longer exercised. Applied: added `tests/test_workspace_policy.py` direct assertion and listed the file as modified.
- Round 1, Minor (structure): named the ignored-file fixture addition. Applied: `*.log` and `src/debug.log` in the updated test bullet.
- Round 2, Important (assumptions): slash-only pruning misclassifies parent directories under trailing-slash wildcards such as `foo/*/` and `build/**/`. Applied: reworked pruning to require plain-query ignored or both slash and immediate-child sentinel queries ignored with patterns ending `/`; added trailing-wildcard regression and evidence.
- Round 2, Important (assumptions): trailing-slash queries on directory symlinks make git exit 128. Applied: real directories only receive slash and sentinel queries; symlinks receive plain only; expanded symlink test to assert no error and plain-only payload.
- Round 2, Important (assumptions): a later-level git failure could silently return partial roots and had no test. Applied: design states a failing level raises and discards collected roots; added late-failure test.
- Round 2, Minor (structure): Size/Files/out-of-scope wording conflicted and the backend call-site comment still said one batch. Applied: corrected Size and out-of-scope text; listed and specified the `backend.py:1657-1658` comment update.
- Round 2, Minor (assumptions): invalid UTF-8 diagnostic decoding was unpinned. Applied: bounded-diagnostic test covers invalid bytes and asserts U+FFFD replacement without decode errors.
- Round 3, Critical (assumptions): the plain-query pruning branch mis-prunes an external `walk_root` directory under a directory-only negation, for example `.gitignore` `build*` plus `!build/`, because plain `build` matches `build*` while `build/` has no match and `build/keep.txt` is not ignored. Not applied; needs a pruning-rule decision and external regression covering directory-only negation. Resolved by user decision before implementation.
- Round 3, Minor (assumptions): `is_dir(follow_symlinks=False)` is an `os.DirEntry` API, not `pathlib.Path` in Python 3.12. Not applied; plan wording should name `os.DirEntry.is_dir(follow_symlinks=False)` or an explicit symlink check.
