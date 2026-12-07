# Release guard: releases never bundle other changes - Plan

> **Status: APPROVED**

**Goal:** Add a mechanical check that fails any pull request that changes release metadata unless the pull request is a release-only PR touching exactly `pyproject.toml` and `CHANGELOG.md`, and make `release.yml` refuse to tag or publish a version whose introducing commit is not release-only.

**Size:** Medium. One new Python CLI with two modes, one new test module, four modified files (two workflows, `tools/publish.py`, and `tests/test_publish.py`), and one repository ruleset update.

**Tech stack:** Python 3.12 (`argparse`, `re`, `subprocess`, `tomllib`, `pathlib`, `packaging.version` in both modes), GitHub Actions YAML, GitHub repository rulesets through `gh api`.

## Evidence

- PR #20 merged `0526974` with `pyproject.toml` bumped to 2.0.0, a 2.0.0 changelog section, `fabriek/.engine-version` set to 2.0.0, and a large set of code and docs files. `git show --stat 0526974` records those paths. `release.yml` runs on every push to `main` (`release.yml:3-6`), and its `resolve` job releases any untagged version on main (`release.yml:103-110`), so that bundled commit was eligible for tagging and publishing with no check that the release metadata was isolated. `060a202` restored `pyproject.toml` and `fabriek/.engine-version` to 1.2.1 and removed the 2.0.0 changelog section before the 2.0.0a1 release. No `v2.0.0` tag exists on the remote, and PyPI has no 2.0.0 release.
- The release PR created by `tools/publish.py --prepare` is already release-only: it names the release branch `release/v<version>` (`tools/publish.py:447`) and creates it at `tools/publish.py:515`, bumps only the version line (`tools/publish.py:176-190`), inserts one changelog section (`tools/publish.py:196-229`), commits only `pyproject.toml` and `CHANGELOG.md` by pathspec (`tools/publish.py:519-522`), and opens a PR titled `release: v<version>` (`tools/publish.py:331-358`). That contract is enforced only by `publish.py`; the direct flow (`tools/publish.py:537-551`) commits with `git add -A` (547), creates the tag (549), and pushes the tag (551) before `release.yml` runs, and a hand-built PR can ignore the contract entirely.
- The desired shape is visible in the 2.0.0a1 release commit `e21088b`: `git show --stat e21088b` records exactly `CHANGELOG.md` (+20) and `pyproject.toml` (+1/-1). The guard must accept `e21088b` and reject `0526974`.
- CI has no release guard today: `ci.yml:8-33` defines only `test` and `image-pins`. The `main` ruleset (id 28693618) requires a pull request and linear history, but its `required_status_checks.required_status_checks` list is empty (checked with `gh api repos/lukedawilson/fabriek/rulesets/28693618` on 2026-12-06). A failing job would not block a merge until the new check is added to the ruleset.
- `release.yml` publishes any untagged version on main (`release.yml:103-110`), and the `release` job creates the tag before building (`release.yml:161-172`). A PR-only guard can be bypassed by a direct push or an admin merge, so the release workflow needs its own pre-tag check.
- The existing `TestReleaseWorkflow` suite (`tests/test_publish.py:698-839`) parses `release.yml` and executes the resolve step in temporary repositories; adding a step does not break it. `tests/test_security_workflow.py` checks workflow structure, and `zizmor.yml` already ignores `ci.yml` for unpinned uses and `release.yml` for excessive permissions, so the new jobs do not need zizmor changes.

## Files

**Create:**

- `tools/release_guard.py` - new CLI with `pr` and `commit` subcommands. PR mode compares base and head git objects. Commit mode validates the release commit and the optional push range.
- `tests/test_release_guard.py` - temporary-repository tests for both modes, an integration test against a real `publish.py --prepare` branch, and workflow wiring tests.
- `planning-docs/087-release-guard.md` - this plan.

`tools/release_guard.py` and the `tools/publish.py` change are tooling paths: `src/fabriek/engine/hostboundary.py:34` lists `tools` in `TOOLING_DIR_NAMES`, so both need a human commit and are not run through the fabriek loop.

**Modify:**

- `.github/workflows/ci.yml` - add top-level `permissions: contents: read`; add the `release-guard` job that runs only on `pull_request`, checks out with `fetch-depth: 0`, installs `packaging`, and runs the PR command. Keep `test` and `image-pins` unchanged.
- `.github/workflows/release.yml` - add `fetch-tags: true` to the `release` job checkout, add a packaging install step and the "Verify the release commit is release-only" step in the `release` job immediately before "Create and push the release tag" (`release.yml:161`). The step runs the commit command with `--rev HEAD` and the branch push base. No other release behavior changes.
- `tools/publish.py` - add the pre-tag guard call to the direct flow at `tools/publish.py:537-551`, immediately before `git tag` (549), raising `PublishError` when the guard exits nonzero. The `--prepare` flow and the consumer-adoption registry are unchanged.
- `tests/test_publish.py` - update four direct-flow tests to the new contract: a same-version cut is refused, a dirty tree without `--no-add` is refused, a changelog-only local commit is pushed to origin before publish, and `git add -A` with a pending non-release file is refused.

**Delete:** none.

**Read (context only):**

- `tests/test_publish.py` - temporary-repository and workflow-test conventions, especially `TestReleaseWorkflow` (698-839).
- `tests/test_security_workflow.py` and `zizmor.yml` - workflow lint expectations.
- `.github/workflows/ci.yml` and `.github/workflows/release.yml` - exact insertion points and existing check names.

## Design

### 1. One guard tool with two modes

`tools/release_guard.py` is a standalone CLI with two subcommands:

- `pr --base <sha> --head <sha> --branch <ref> --title <title>` compares two committed trees and validates a pull request.
- `commit --rev <sha> [--before <sha>]` validates the commit that introduces the published version and, when a push base is supplied, the whole push range.

Both modes are read-only. They run `git` through `subprocess` with argument lists, never a shell. They read blobs with `git show <rev>:<path>` and diffs with `git diff --name-only --no-renames`, so they do not depend on the working tree or on which commit is checked out. The only path resolution is through git's object database.

The CLI imports `packaging.version` at module level and uses the rest of the standard library. Both workflow jobs install `packaging` before running the guard: the CI guard job has its own install step, and the release job installs it before the pre-tag check. The package is not a direct project dependency, so the explicit install is required in both places.

Rejected: a single shell block in the workflow. It cannot be unit-tested, parses YAML and changelog text in shell, and duplicates logic between the PR and release paths.
Rejected: a pytest-only check. It has no clean way to receive the PR base and head SHAs and would run the whole test environment for a metadata comparison.
Rejected: separate PR and commit scripts. They would duplicate version parsing, changelog parsing, and file-set checks.

### 2. Release metadata detection

A pull request changes release metadata when any of these is true relative to the merge base (`git merge-base <base> <head>`):

- the `[project].version` in `pyproject.toml` differs between the merge base and head,
- the head `CHANGELOG.md` contains a release heading whose version inside the brackets is not present in the merge base, or
- a release heading present in the merge base is absent from the head.

Detection uses the merge base so a stale non-release PR is not misclassified when the base tip has moved. The release and repair content checks in Design 3 and Design 10 use the PR base tip, not the merge base. A stale release or repair PR therefore fails the content checks and must be rebased; a stale non-release PR passes because the PR itself does not change release metadata.

A date-only edit to an existing heading is not a new release version, and a typo fix inside an old section is not a release. A release PR requires the version change and the new heading to agree on the head version. A repair PR requires the version change and the removed heading to agree on the base version. Any other combination fails: "version bump without a release section", "release section without a version bump", "release section removed without a version change", or "release section and version do not name the same version".

Rejected: trigger on any `pyproject.toml` or `CHANGELOG.md` change. That would block dependency-only pyproject edits and changelog typo fixes.
Rejected: trigger only on the pyproject version. That would miss a changelog-only release heading that the release workflow would later publish under the existing version.
Rejected: detect release metadata against the base tip. A non-release PR branched before a release and re-pushed after it would appear to change release metadata, because the base tip has a newer version and heading; the guard would fail an unrelated PR.

### 3. Release PR contract

When the PR changes release metadata relative to the merge base, it must satisfy all of the following:

1. The head version is canonical PEP 440 (`str(Version(raw)) == raw`) and greater than the base version.
2. The head branch is exactly `release/v<version>`.
3. The PR title is exactly `release: v<version>`.
4. The changed file set is exactly `pyproject.toml` and `CHANGELOG.md`. No third file is allowed.
5. The head `pyproject.toml` is byte-for-byte equal to `replace_version_line(base_pyproject, version)`. The replacement uses the same single-line regex as `publish.py` and parses the result back with `tomllib`. Any other pyproject change fails.
6. The head `CHANGELOG.md` equals the base with exactly one new section inserted at the first release heading (`## [` line). Define `idx` as the byte offset of the first release heading in the base, or `len(base)` when the base has no release heading. The head must equal `base[:idx] + new_section + base[idx:]`. The new section starts with a line exactly `## [<version>] - YYYY-MM-DD`, has a non-empty body, and is the first release heading in the head. The preamble `base[:idx]` and the existing content `base[idx:]` are preserved byte-for-byte. If the base has no release heading, `idx` is `len(base)` and the insertion uses the same two-newline rule as `render_changelog`.

Detection of release metadata uses the merge base (Design 2). When the PR is a release PR or a repair PR, the file-set and content checks use the PR base tip from the event payload (`github.event.pull_request.base.sha`), not the merge base. This matches `publish.py`'s `ensure_at_origin` requirement and rejects a release or repair PR whose branch is behind base. The ruleset does not require branches to be up to date (`strict_required_status_checks_policy` is false), so GitHub does not re-run the check when the base moves. A release PR that passes and is then left stale can merge with an old green check; the commit guard in `release.yml` is the backstop. It re-validates the changelog against the push base (or the release commit's parent when there is no push base) and refuses to tag if the new section is no longer the first release heading, so a stale release is caught before publishing, leaving the version unreleased until the changelog is corrected. A stale non-release PR is not affected: detection against the merge base sees no release metadata change, and the base-tip checks do not run for it. Setting the repository-wide up-to-date requirement is a separate ruleset decision and is not part of this plan.

Rejected: trust the branch name and title only. A crafted branch can satisfy those and still bundle code.
Rejected: allow extra files in a release PR. The 2.0.0 version bump in PR #20 was exactly a release entry bundled with code, docs, and an engine pin.
Rejected: use the merge base for the release and repair content checks. It would let a stale release PR pass with a release section that is out of order relative to newer base content, and the pre-tag guard would then refuse to publish it.
Rejected: require exactly one commit. A rebase-merged release PR may have a release commit plus a changelog-only follow-up. The file-set and content checks are the contract; the commit mode handles multi-commit pushes when a push range is known.

### 4. Release commit guard

The `commit` mode runs before `release.yml` creates the tag and before `publish.py`'s direct flow creates a local tag. It validates the checkout that would be published:

1. Resolve `rev` to a commit and read `[project].version` from `pyproject.toml` at that commit. Require a canonical version.
2. Require the target version to be greater than the version at `--before` when a non-zero base is supplied. Require it to be greater than the highest version among `v*` tags in the repository's tag set, excluding `v<version>` itself. This prevents a hand-built release commit for an older version from being published after a newer release, including when the newer tag is on a descendant commit. The release job fetches tags so the set is complete; the direct flow fetches tags before the guard. If there are no tags, only the base comparison applies.
3. Find the line that contains the version assignment. Run `git blame --porcelain -L <line>,<line> <rev> -- pyproject.toml` and take the blame commit SHA.
4. Require the blame commit's subject to be `release: v<version>` followed by whitespace or end of line. This accepts a direct `release: v0.3.0` commit and a squash merge subject such as `release: v0.3.0 (#42)`, and rejects `release: v0.3.0-extra`.
5. Require the blame commit's diff against its first parent to change exactly `pyproject.toml` and `CHANGELOG.md`.
6. Choose the content base: when `--before` is supplied and is not all zeros, use the `before` tree. Otherwise use the blame commit's first parent. Require the pyproject text at `rev` to equal `replace_version_line(content_base_pyproject, version)`. Require the changelog text at `rev` to equal the content-base changelog with exactly one new section inserted at its first release heading, using the same formula as the PR mode. This catches a dependency edit or a changelog typo that was committed before the release commit in the same push.
7. If `--before` is supplied and is not all zeros, require `git diff --name-only --no-renames <before> <rev>` to change exactly the same two files. This is the whole push, so a code commit earlier in the push fails even when the final commit is a clean release commit. The content check in step 6 also compares against `before`, so a dependency or changelog edit before the release commit fails even though the changed file set is still the two release files.
8. If `--before` is absent, empty, or all zeros, use the blame commit's first parent as the range base. Require `git diff --name-only --no-renames <blame_parent> <rev>` to change exactly the same two files. This covers a tag push and a manual dispatch, where there is no push range. It allows a rebase-merged release commit followed by a changelog-only commit, and it rejects a later code commit. It cannot see a code commit that was already committed before the release commit, because there is no push range. Tag pushes and manual dispatches are therefore not a recovery path for a guard violation; the main-push path with `--before` is the control.

The step runs before "Create and push the release tag" (`release.yml:161-172`). A failure stops the job before the tag, the build, the PyPI publish, and the GitHub Release. The tag is not created, so the version remains untagged.

Recovery: re-running is only for environmental failures, such as a transient checkout failure; the re-run reuses the original event payload, including the original `--before`. A guard violation is deterministic, so re-running it repeats the same failure. The recovery for a guard violation is a repair PR (Design 10) or a new version. A later push that includes code after the release commit fails the range check by design; it does not publish the version. A manual dispatch is not a recovery path for a guard violation, because it has no push range. The plan does not add tag deletion or tag moving to the recovery path, because the guard runs before the tag exists on the main-push path.

Rejected: rely only on the PR guard. A direct push or an admin merge bypasses pull requests entirely.
Rejected: inspect only the commit's own diff. A push can contain a code commit followed by a clean release commit; the commit's own diff would pass.
Rejected: always require the blame commit to equal `rev`. That would reject a rebase-merged release PR with a changelog-only follow-up commit and would fail the tag-push re-run for that shape.

### 5. CI wiring

`.github/workflows/ci.yml` gains a top-level `permissions: contents: read` block. The existing `test` and `image-pins` jobs need no permissions beyond checkout and Python, so read-only is sufficient and safer than the current default.

The new job is:

```yaml
  release-guard:
    if: github.event_name == 'pull_request'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - name: Install guard dependency
        run: pip install packaging
      - name: Verify release PRs are release-only
        env:
          BASE_SHA: ${{ github.event.pull_request.base.sha }}
          HEAD_SHA: ${{ github.event.pull_request.head.sha }}
          HEAD_REF: ${{ github.head_ref }}
          PR_TITLE: ${{ github.event.pull_request.title }}
        run: |
          python tools/release_guard.py pr \
            --base "$BASE_SHA" \
            --head "$HEAD_SHA" \
            --branch "$HEAD_REF" \
            --title "$PR_TITLE"
```

`fetch-depth: 0` is required because `actions/checkout` on `pull_request` checks out the merge ref; the guard needs both the base commit and the head commit in the object database. The job ID is `release-guard` and there is no job-level `name:`, so the check context is `release-guard`. The existing check runs (`test`, `image-pins`, `resolve`, `release`) confirm that job IDs become the check names.

Rejected: add the guard to the existing `test` job. The `test` job is not a required check today, and a separate job gives a stable required context without lengthening the test job's output.
Rejected: run the guard on every push. The PR event carries the base and head SHAs; commit validation on main has its own path in `release.yml`.

### 6. Release workflow wiring

Add a packaging install step and the guard step to the `release` job, immediately before "Create and push the release tag" at `release.yml:161`:

```yaml
      - name: Install guard dependency
        run: pip install packaging
      - name: Verify the release commit is release-only
        env:
          BEFORE: ${{ github.ref_type == 'branch' && github.event.before || '' }}
        run: |
          python tools/release_guard.py commit --rev HEAD --before "$BEFORE"
```

The release job already uses `actions/checkout@v4` with `fetch-depth: 0` and Python 3.12. Add `fetch-tags: true` to that checkout so the tag set used by Design 4 step 2 is explicit; `fetch-depth: 0` already fetches tags, but the explicit input records the dependency. `git blame`, the tag list, and the range diff are then available with no other checkout change. The install step is before the guard because `packaging` is imported at module level.

`BEFORE` is populated only for branch pushes. On a tag push, the previous ref is a tag, not the comparison base for the push, and `github.event.before` is not the right boundary. On a manual dispatch, there is no push range. In both cases the guard uses the blame commit's first parent as the range base, as described in Design 4 step 8. This accepts a release commit followed by a changelog-only commit and rejects a release commit followed by a code commit. The recovery path for a failed main-push guard is in Design 4.

Rejected: put the guard after the tag step. A failed guard would leave a tag pointing at a commit that was never published, and the next push would see the version as tagged and skip the release.
Rejected: pass `github.event.before` for tag pushes. The previous tag's commit can be far behind the release commit, and the range diff would include code that was already merged before the release PR, causing a false failure.

### 7. Required check and ruleset update

The guard is advisory until the `release-guard` context is required on the `main` ruleset. After the guard job is merged to main, update ruleset 28693618. The update must preserve every existing rule and change only the required status checks list. Use this shape:

```sh
gh api repos/lukedawilson/fabriek/rulesets/28693618 > /tmp/ruleset.json
jq '{
  name: .name,
  target: .target,
  enforcement: .enforcement,
  conditions: .conditions,
  rules: (.rules | map(
    if .type == "required_status_checks" then
      .parameters.required_status_checks = [{"context": "release-guard"}]
    else . end
  )),
  bypass_actors: .bypass_actors
}' /tmp/ruleset.json > /tmp/ruleset-update.json
gh api --method PUT repos/lukedawilson/fabriek/rulesets/28693618 \
  --input /tmp/ruleset-update.json
```

This is an administrator action, not part of the code PR. It must run after the job exists on main, otherwise unrelated PRs have no `release-guard` check to satisfy and are blocked. PRs opened before the update have no `release-guard` check run and stay blocked until they are re-pushed or rebased; update when no PRs are open, or ask the authors to push a new commit. The update leaves `strict_required_status_checks_policy` at its current false value; requiring up-to-date branches is a separate ruleset decision. The update preserves `non_fast_forward`, `copilot_code_review`, `pull_request`, `required_linear_history`, and `bypass_actors`.

Rejected: add the required check in the same PR that introduces the job. The ruleset would require a check that does not exist on other open PRs until this PR merges.
Rejected: overwrite the ruleset with a hand-written payload. The live ruleset has other rules and fields that a hand-written replacement would drop.

### 8. Failure behavior

Every violation raises a `GuardError` with a message that names the rule and the offending value. `main` catches `GuardError`, prints `release guard: <message>` to stderr, and exits 1. Missing arguments, missing refs, unreadable blobs, and failed git commands are all loud failures. The tool never edits files, creates tags, or calls the network.

Rejected: print warnings and exit 0. A required check only blocks when the job fails.

### 9. The engine pin is not a release file

A release PR must change exactly `pyproject.toml` and `CHANGELOG.md`. `fabriek/.engine-version` is not part of the release PR contract: `publish.py` does not touch it, and the 2.0.0a1 release left it at 1.2.1. A PR that changes the engine pin alongside a version bump fails the guard. If the engine pin must move, it moves in a separate PR and is reviewed on its own. The repair shape in Design 10 is the only exception: it may restore `.engine-version` to the last released tag's version.

Rejected: allow `.engine-version` in a release PR. That would re-open the exact bundling class this plan closes.

### 10. Repair PRs

A repair PR restores release metadata after a retracted release. It is not a release, and the release PR rules do not apply. The guard accepts a repair PR only when all of the following hold:

1. The head branch matches `^(chore|fix)/restore-release-metadata$`.
2. The title matches `^(chore|fix): restore (?:[0-9][0-9A-Za-z.-]* )?release metadata$`. This accepts `chore: restore release metadata` and `chore: restore 1.2.1 release metadata`.
3. The changed file set is a subset of `pyproject.toml`, `CHANGELOG.md`, and `fabriek/.engine-version`. Both `pyproject.toml` and `CHANGELOG.md` must be changed.
4. The base version has no `v<base_version>` tag. The base version is the retracted version.
5. The head version equals the highest version among `v*` tags reachable from the base, and is lower than the base version.
6. The head `pyproject.toml` equals `replace_version_line(base_pyproject, head_version)`.
7. The head `CHANGELOG.md` equals the base with the first release section removed. The removed section's version equals the base version, and the text before that section and from the next release heading onward is byte-identical to the base.
8. If `fabriek/.engine-version` changes, the head content equals the head version.

Rule 4 is the control that prevents a repair PR from retracting a published release. A repair whose base version already has its `v<base_version>` tag fails.

The PR mode checks the repair shape before the release rules. A PR that looks like a repair (branch and title match) but fails any repair rule fails with a repair-specific message. A PR that does not look like a repair and changes release metadata is evaluated as a release PR and fails the release rules. This keeps the exception narrow: a repair can only restore to the last released tag, never to an arbitrary version.

The real repair commit `060a202` is the fixture: it changes `pyproject.toml` from 2.0.0 to 1.2.1, removes the 2.0.0 changelog section, and restores `fabriek/.engine-version` to 1.2.1. The highest tag reachable from its parent is `v1.2.1`.

Rejected: allow any PR that lowers the version or removes a changelog section. That would let a repair silently retract a release or smuggle code alongside the metadata.
Rejected: require an admin bypass for every repair. The `060a202` cleanup would be blocked, and a bypass is not a mechanical control.

### 11. Direct publish flow

`publish.py` has two paths: `--prepare`, which opens a release PR, and the direct flow (`tools/publish.py:537-551`), which writes the release metadata, commits, tags, and pushes in one step. The direct flow can bundle unrelated work through `git add -A` (547) and creates the tag (549) before `release.yml` runs, so a PR-only guard cannot stop it.

The direct flow gains a pre-tag guard call. After the commit is made and before `git tag`, it fetches tags (`git fetch --tags origin`) and runs `python tools/release_guard.py commit --rev HEAD --before "$(git rev-parse origin/<base>)"` in the same repository, where `<base>` is the base branch the direct flow is releasing from (normally `main`). If the local branch has a committed code change before the release commit, `origin/<base>` is behind it, so the push-range and content checks see the code and fail. If the branch is at the origin tip and the commit is release-only, the guard passes. If the guard exits nonzero, `publish.py` raises a `PublishError` with the guard's message and exits before creating or pushing the tag. The local release commit remains; the user resets that commit and retries with `--prepare` or a clean direct run. The tag is never created for a bundled direct-flow commit.

The guard's `--before` is the origin tip, not the merge base. If the local branch has diverged from origin (for example a rebase), the range is the local commits since the origin tip; the guard fails if any of them are not release metadata. This is deliberately strict: the direct flow should release from the same commit range that `release.yml` would see on the main push. To recover from a failed direct-flow guard, reset the failed local release commit (for example `git reset --soft HEAD^` or `git reset --hard origin/main` after confirming no wanted local work), fix the tree, and retry. Simply cleaning the tree and retrying stacks a second release commit and leaves the version line blaming the first one.

The direct flow with `--no-add` commits only the two release files and passes when those are the only changes. The direct flow without `--no-add` passes only when the dirty work is limited to the two release files; a dirty code file fails the guard before the tag. A committed code change before the release commit also fails, even when the final commit is release-only. This is the release-only contract at the tool boundary, not just at the pull request boundary.

Rejected: call the guard with `--rev HEAD` and no `--before`. It would validate only the final commit's own diff and miss a committed code change immediately before it, which is the direct-flow bundling shape this design closes.

Rejected: remove the direct flow. It is an existing manual escape hatch, and removing it is a breaking change. Gating it preserves the escape hatch without the bundling path.
Rejected: rely only on the tag-push guard. The tag is already pushed before `release.yml` runs, so a failure leaves a published tag that blocks retries.

## Assumptions

- Verified: `0526974` changed `CHANGELOG.md`, `fabriek/.engine-version`, `pyproject.toml`, and many code and docs files in one commit - `git show --stat 0526974`.
- Verified: `e21088b` changed only `CHANGELOG.md` and `pyproject.toml` - `git show --stat e21088b`.
- Verified: `publish.py --prepare` names the release branch `release/v<version>` (`tools/publish.py:447`), creates it (`:515`), commits only the two release files (`:519-522`), and titles the PR `release: v<version>` (`:331-358`).
- Verified: `publish.py`'s direct flow commits with `git add -A` (`:547`), creates the tag (`:549`), and pushes the branch and tag (`:550-551`) before `release.yml` runs - `tools/publish.py:537-551`.
- Verified: `release.yml` releases any untagged version on main and tags before building - `release.yml:103-110`, `161-172`.
- Verified: `060a202` is a repair commit: parent `0526974`, changes `CHANGELOG.md`, `fabriek/.engine-version`, `pyproject.toml`; it lowers the version from 2.0.0 to 1.2.1 and removes the 2.0.0 section - `git show --stat 060a202`, `git log -1 --format=%s 060a202`.
- Verified: `git ls-remote --tags origin` on 2026-12-06 shows `v2.0.0a1` at `e21088b` as the highest remote tag on main. `v1.2.1` is the highest `v*` tag reachable from `0526974` and is an ancestor of it - `git ls-remote --tags origin`, `git tag --merged 0526974 --list 'v*' --sort=version:refname` after `git fetch --tags origin`.
- Verified: the release job's checkout has `fetch-depth: 0`; adding `fetch-tags: true` makes the tag dependency explicit - `release.yml:155-157`.
- Verified: the `main` ruleset has no required status checks and allows squash and rebase with linear history - `gh api repos/lukedawilson/fabriek/rulesets/28693618` on 2026-12-06.
- Verified: existing check run names match job IDs (`test`, `image-pins`, `resolve`, `release`), so a job keyed `release-guard` produces the `release-guard` context.
- Verified: `packaging` is not a direct project dependency; `.venv` has packaging 26.3 transitively. Both workflow jobs install it explicitly, and the tool imports it at module level.
- Unverified: the repository administrator will run the ruleset update after merge, when no open PRs need the new check. The exact command and verification are in the Verification plan.

## Tests

`tests/test_release_guard.py` drives the real CLI through `subprocess` against temporary git repositories, following the pattern in `tests/test_publish.py`. No git or file IO is mocked.

PR mode:

- A code-only PR passes with "no release metadata change".
- A changelog prose fix that does not add a version heading passes.
- A date-only edit to an existing changelog heading passes.
- A pyproject dependency change that does not change the version passes.
- A stale non-release PR branched before a release and re-pushed after it passes, because detection uses the merge base and the base-tip checks do not run for a non-release PR.
- A stale release PR whose base advances by a code file after the branch is cut fails.
- A release PR that edits the changelog preamble (the text before the first release heading) fails.
- A version bump plus a code file fails, naming the extra file.
- A new changelog version heading plus a code file, with no version bump, fails.
- A valid release branch created by `publish.py --prepare --yes --no-pr` passes. This proves the guard and the real release tool agree.
- A valid release PR with the wrong branch name fails.
- A valid release PR with the wrong title fails.
- A valid release PR that also changes `README.md` fails.
- A release PR whose pyproject change includes a dependency edit fails.
- A release PR that edits an old changelog section fails.
- A release PR whose new changelog section is empty fails.
- A release PR whose version is lower than the base fails.
- A release PR with a non-canonical version string (for example `2.0.0-alpha1`) fails with a version error.
- A release PR whose changelog heading names a different version than pyproject fails.
- A repair PR with the `060a202` shape passes: base `0526974`, head `060a202`, branch `chore/restore-release-metadata`, title `chore: restore 1.2.1 release metadata`.
- A repair PR that also changes a code file fails.
- A repair PR whose head version is not the last released tag fails.
- A repair PR whose changelog does not remove the base version section fails.
- A repair PR whose `.engine-version` does not match the head version fails.
- A repair PR whose base version already has its `v<base_version>` tag fails.
- A changelog section removal without a version change fails.
- A repair-shaped PR (branch and title match) with a release-style version increase fails with the repair message.

Commit mode:

- A squashed release commit touching only the two files passes.
- A release commit whose pyproject diff includes a dependency edit fails.
- A release commit that also changes a code file fails.
- A push with a dependency-only pyproject commit before the release commit fails, because the content check uses the push base.
- A push with a changelog typo commit before the release commit fails, because the content check uses the push base.
- A later code commit after a clean release commit fails when no push base is supplied, because the blame-parent range includes the code commit.
- A tag push (no push base) with a release commit followed by a changelog-only follow-up commit passes.
- A tag push (no push base) with a release commit followed by a code commit fails.
- A push with a code commit followed by a clean release commit fails when the push base is supplied.
- A push with a release commit followed by a changelog-only follow-up commit passes when the push base is supplied.
- A release commit with no changelog section fails.
- A version bump with a non-release subject fails.
- A commit-mode release with a non-canonical version fails.
- A commit-mode release whose blame subject is `release: v<version>-extra` fails.
- A release commit for a version lower than the highest `v*` tag in the repository tag set fails.
- A tag push for an older version when a newer tag exists on a descendant commit fails.
- A release commit for a version whose own `v<version>` tag already exists passes, exercising the own-tag exclusion.
- A release commit for a version lower than the push-base version fails.

Direct flow:

- `publish.py` with a clean tree containing only the release metadata changes commits, passes the guard, tags, and pushes; the tag points at the release commit.
- `publish.py` with a dirty code file and no `--no-add` fails before creating or pushing a tag; the commit exists but no tag does.
- `publish.py --no-add` with a dirty code file passes and leaves the code file dirty; the tag points at the release-only commit.
- A local code commit before the release commit fails before the tag is created, because the guard's `--before` is the origin tip and the range includes the local code commit.
- A local dependency-only commit before the release commit fails before the tag is created, because the pyproject content check uses the origin tip.

Workflow wiring:

- `ci.yml` has a `release-guard` job that runs on `pull_request`, uses `fetch-depth: 0`, installs `packaging`, and calls the PR command with the four arguments.
- `release.yml` sets `fetch-tags: true` on the release job checkout.
- `release.yml` has an "Install guard dependency" step before "Verify the release commit is release-only", and both are before "Create and push the release tag"; the guard step calls the commit command with `--rev HEAD` and the branch push base.
- The ASCII test and the existing publish workflow tests still pass.

Implementation note: the direct-flow guard changes four existing `tests/test_publish.py` expectations. A same-version cut is now refused because the target must be greater than the push-base version; a dirty tree without `--no-add` is refused; a local changelog-only commit must be pushed to origin before the guard can validate it; and `git add -A` with a pending non-release file is refused. The tests were updated to the new contract and pass.

## Verification plan

1. Run the new tests: `pytest tests/test_release_guard.py -q`.
2. Run the release workflow regression tests: `pytest tests/test_publish.py -q`.
3. Run the non-Docker suite: `pytest tests/ -m "not docker" -q`.
4. Run the ASCII guard: `pytest tests/test_repo_ascii.py -q`.
5. Fetch tags, then probe the real history:
   - `git fetch --tags origin`
   - `python tools/release_guard.py commit --rev e21088b` exits 0 and reports a release-only commit for 2.0.0a1. This is the no-push-base path, using the blame parent as the range base. It also exercises the own-tag exclusion, because `v2.0.0a1` exists.
   - `python tools/release_guard.py commit --rev 0526974` exits 1 with the subject error, because the version line's blame commit is not a release commit. The temporary-repository test for a release commit that also changes a code file exercises the file-set error.
   - `python tools/release_guard.py commit --rev e21088b --before 060a202` exits 0, covering the push-range path.
   - `python tools/release_guard.py pr --base 0526974 --head 060a202 --branch chore/restore-release-metadata --title "chore: restore 1.2.1 release metadata"` exits 0. This is the real `060a202` repair shape.
6. The direct-flow tests in step 1 prove that a bundled direct-flow commit fails before the tag is created. No real direct-flow run is needed.
7. After the code PR merges, update ruleset 28693618 with the command in Design 7, when no open PRs need the new check. Verify with:
   - `gh api repos/lukedawilson/fabriek/rulesets/28693618 --jq '.rules[] | select(.type == "required_status_checks")'`
   - `gh api repos/lukedawilson/fabriek/rulesets/28693618 --jq '[.rules[].type]'`
   - The first output contains `release-guard`. The second output still lists `non_fast_forward`, `copilot_code_review`, `pull_request`, and `required_linear_history`, and includes `required_status_checks`.
8. Open a scratch pull request that changes the version and a code file. Confirm that `release-guard` fails and the pull request cannot merge. Close the scratch pull request without merging.
9. On the next real release PR, confirm that `release-guard` passes. On the next release workflow run, confirm that "Verify the release commit is release-only" passes before the tag step.

## Out of scope

- Changing `publish.py`'s consumer-adoption registry, release-note rendering, or `--prepare` flow. The direct flow gains only the pre-tag guard call.
- Release-note wording, consumer adoption sections, or the rule that release notes describe consumer-only changes. `publish.py` remains responsible for those.
- A changelog prose linter, date ordering, or duplicate-section detection beyond the release section shape.
- Tag deletion or tag movement as a recovery path. The guard runs before the tag on the main-push path.
- A general release rollback or retraction workflow. The repair shape only restores metadata to the last released tag.
- Adding `.engine-version`, `README.md`, or any other file to the release PR contract.
- Changing the existing `test` job into a required check, or changing other repository rules.
- Updating `docs/` or `README.md` for this internal check.
- A security boundary against a maintainer who edits the guard, its tests, and the workflow together. The required `release-guard` context prevents silently removing the job, but code review remains the control for deliberate edits.

## Sequencing

1. Start from a clean worktree at `origin/main` in a new branch. Do not reuse or reset the existing `docs/backend-plugin-api-plan` worktree; it is on an unrelated docs branch. Copy this plan file (`planning-docs/087-release-guard.md`) into the new worktree and commit it with the code PR.
2. Write `tests/test_release_guard.py` first, run it red, then implement `tools/release_guard.py` until green. Refactor after green. The first red tests cover the release PR, repair PR, and commit modes.
3. Add the pre-tag guard call to `tools/publish.py`'s direct flow, with a red test that proves a bundled direct-flow commit does not create a tag. Then add the `release-guard` job to `ci.yml` and the packaging install plus commit step to `release.yml`; add the wiring assertions to the test module.
4. Run `pytest tests/test_release_guard.py tests/test_publish.py -q`, the non-Docker suite, and the ASCII test.
5. Open a PR containing `tools/release_guard.py`, the `tools/publish.py` direct-flow change, the test module, the two workflow edits, and the copied plan document. This PR is not a release PR: it must not change the version or add a release heading, so its own `release-guard` job must pass as a non-release PR. Both `tools/release_guard.py` and `tools/publish.py` are tooling paths, so the human commit note in the plan applies to both.
6. After merge, run the ruleset update as a separate administrator action when no open PRs need the new check. Then run the scratch-PR check from the Verification plan.
7. Do not merge the plan's PR without an explicit instruction from the user.

## Decisions (recorded ready)

1. The guard is a standalone Python CLI in `tools/release_guard.py` with `pr` and `commit` modes. The `pr` mode handles release PRs, repair PRs, and non-release PRs. Detection uses the merge base; release and repair content checks use the PR base tip.
2. Release metadata means a pyproject version change, a new changelog version heading, or a removed changelog version heading. A changelog typo fix or a date edit to an existing heading is not a release.
3. A release PR must change exactly `pyproject.toml` and `CHANGELOG.md`, use branch `release/v<version>`, use title `release: v<version>`, change only the pyproject version line, and insert exactly one new section using the `render_changelog` insertion formula. The preamble and all existing changelog sections are preserved byte-for-byte.
4. The PR check detects release metadata against the merge base, then compares a release or repair PR against the PR base tip from the event payload. A stale non-release PR is not misclassified. The ruleset does not require up-to-date branches, so a stale release or repair PR can merge with an old green check; the pre-tag commit guard is the backstop and will refuse to publish a release whose changelog section is no longer first.
5. The commit check requires the version line's blame commit to have a subject of `release: v<version>` followed by whitespace or end of line, and that commit's own diff to be exactly the two files. With a push base, the whole push must also be exactly the two files, and the pyproject and changelog content are checked against the push base. Without a push base, the range from the blame commit's first parent to the released commit must be exactly the two files, and the content is checked against the blame parent. The target version must be greater than the push-base version and the highest `v*` tag in the repository tag set other than its own tag.
6. The CI job is named `release-guard`, runs only on `pull_request`, and is added to the `main` ruleset's required checks after the job is on main.
7. The release workflow installs `packaging`, then runs the commit guard before creating the tag. A failure stops the release before the tag, build, PyPI publish, and GitHub Release.
8. The guard imports `packaging.version` at module level. Both workflow jobs install `packaging` explicitly.
9. The engine pin is not a release file. A release PR that changes `fabriek/.engine-version` fails; a repair PR may restore it to the last released tag's version.
10. `publish.py`'s `--prepare` flow and consumer-adoption registry are unchanged. The direct flow fetches tags and gains a pre-tag guard call with `--before` set to the origin tip of the base branch, so a bundled direct-flow commit, including a committed code change before the release commit, is rejected before the tag is created.
11. A repair PR is accepted only for branch `^(chore|fix)/restore-release-metadata$` and the matching title, restoring the version to the highest reachable `v*` tag and removing the base version's changelog section.
12. If a main-push release guard fails, re-run only for environmental failures. A guard violation is deterministic; the recovery is a repair PR or a new version. A manual dispatch is not a recovery path for a guard violation because it has no push range. A later push that includes code after the release commit fails by design.

## Review findings (recorded ready)

### Round 1

1. Critical: the Evidence claimed the 2.0.0 release was published from `0526974`, but the current history has no `v2.0.0` tag and no PyPI 2.0.0 release. Changed the Evidence to state that PR #20 merged a bundled 2.0.0 version bump, that `release.yml` made it eligible for publication, and that `060a202` reverted the bump before the 2.0.0a1 release. Changed the Design 3 sentence that called it "the 2.0.0 failure" to "the 2.0.0 version bump in PR #20".
2. Important: Design 3 claimed a stale release PR fails, but the live ruleset has `strict_required_status_checks_policy: false`, so GitHub does not re-run the check when the base moves. Changed Design 3 and Decision 4 to state that a stale release PR can merge with an old green check and that the pre-tag commit guard is the backstop. Did not set the repository-wide up-to-date requirement; that is a separate ruleset decision outside this plan.
3. Important: the ruleset verification command printed only the `required_status_checks` rule, so it could not show that the other rules survived. Added a second query for `[.rules[].type]` and an explicit check for `non_fast_forward`, `copilot_code_review`, `pull_request`, and `required_linear_history`.
4. Minor: the probe expected `commit --rev 0526974` to name bundled files, but the subject check runs first. Changed the probe to expect the subject error and pointed to the temporary-repository test that exercises the file-set error.
5. Minor: the plan creates a tooling path without the repository's tooling-path statement. Added the `src/fabriek/engine/hostboundary.py:34` note that `tools` is a tooling directory and that `tools/release_guard.py` needs a human commit. Changed the Sequencing PR contents to include this plan document.
6. Minor: three stated behaviors had no test. Added tests for a date-only edit to an existing changelog heading, a non-canonical version string, and a release commit whose pyproject diff includes a dependency edit.

### Round 2

1. Critical: the reviewer repeated the Round 1 claim that the Evidence says 2.0.0 was published. The plan had already been corrected to say PR #20 merged a bundled version bump, `release.yml` made it eligible, and `060a202` reverted it; no `v2.0.0` tag or PyPI 2.0.0 exists. No further change.
2. Important: the direct `publish.py` flow (`tools/publish.py:537-551`) commits with `git add -A`, tags, and pushes before `release.yml` runs, so a PR-only guard cannot stop it. Added Design 11: the direct flow calls the commit guard before tagging and raises `PublishError` on failure, so a bundled direct-flow commit never creates a tag. Added direct-flow tests and updated the Files, Out of scope, Sequencing, and Decisions sections.
3. Important: a tag push after a rebase merge with a release commit plus a changelog-only follow-up would fail the old no-push-base rule because the blame commit was not HEAD. Changed Design 4 step 8 to use the blame commit's first parent as the no-push-base range base; this accepts a changelog-only follow-up and rejects a later code commit. Added commit-mode tests and the no-before probe.
4. Important: the claim that "a later push retries" was false after a pre-tag failure. Added the Recovery paragraph in Design 4: re-run the failed release workflow or dispatch on the release commit; a later push containing code fails by design. Removed the false retry claim.
5. Important: commit mode had no version monotonicity check, so a hand-built older version could be published after a newer release. Added Design 4 step 2 and Decision 5: the target must be greater than the push-base version and the highest reachable `v*` tag other than its own. Added tests.
6. Important: Design 1 claimed commit mode was stdlib-only while Design 4 required PEP 440 canonicality. Changed the guard to import `packaging.version` at module level and added an install step to both workflow jobs; updated Assumptions, Design 6, and Decision 8.
7. Important: the reviewer repeated the Round 1 stale-PR finding. The plan already states that the ruleset does not require up-to-date branches and that the pre-tag commit guard is the backstop. No further change.
8. Important: the guard would have blocked the `060a202` repair PR. Added Design 10: a narrow repair PR shape with branch `^(chore|fix)/restore-release-metadata$`, a matching title, a version equal to the highest reachable `v*` tag, the base version's changelog section removed, and an optional `.engine-version` restore. Added repair tests and the real `060a202` probe.
9. Minor: `tools/publish.py:447` names the branch and `:515` creates it. Fixed the Evidence and Assumptions citations.
10. Minor: `CHANGELOG.md:1` is an H1, so the new section is the first release heading (`## [` line), not the first heading. Fixed Design 3 rule 6.
11. Minor: PRs opened before the ruleset update have no `release-guard` check run and stay blocked. Added the note to Design 7 and the Verification plan.

### Round 3

1. Critical: the changelog insertion rule compared the head preamble before the previous first heading with the base while also expecting the new section in that preamble, so it would reject a real release commit such as `e21088b`. Replaced rule 6 with `head == base[:idx] + new_section + base[idx:]`, where `idx` is the first release heading, and added a preamble-edit test.
2. Critical: commit mode compared pyproject and changelog content against the blame parent, so a push with a dependency edit or changelog typo before the release commit passed. Changed Design 4 step 6 to use the `--before` tree as the content base when a push base is supplied; the blame parent is used only on the no-push-base path. Added tests for both cases.
3. Critical: the direct flow's pre-tag guard had no push base, so a committed code change before the release commit was invisible and the direct flow tagged and pushed it. Changed Design 11 to fetch tags and call `commit --rev HEAD --before "$(git rev-parse origin/<base>)"`; added a direct-flow test and rejected the no-`--before` call.
4. Important: a stale non-release PR could be classified as a release PR because detection used the base-tip diff. Changed Design 2 to detect against the merge base; base-tip content checks now apply only to release and repair PRs. Added the stale non-release and stale release tests.
5. Important: the recovery text told users to re-run or dispatch after a guard violation, which repeats a deterministic failure and cannot see the push range. Replaced it with: re-run only for environmental failures; recover a guard violation with a repair PR or a new version; dispatch is not recovery.
6. Important: the tag-state assumption was false because the remote has `v2.0.0a1` at `e21088b`. Corrected the Assumptions, added `git fetch --tags origin` to the Verification plan, and added the own-tag exclusion test.
7. Important: version monotonicity only saw tags reachable from `rev`, so a newer tag on a descendant was invisible. Changed it to compare against the highest `v*` tag in the repository tag set excluding its own tag; added `fetch-tags: true` to the release checkout and a descendant-tag test.
8. Important: repair rule 4 had no negative test. Added the base-version-already-tagged repair test and the Design 10 control sentence.
9. Important: the stale release PR had no test. Added it.
10. Minor: Files omitted `tools/publish.py`, and Size/Tech stack said stdlib/PR mode. Fixed both.
11. Minor: the Sequencing worktree note was inaccurate. Reworded it and said to copy the untracked plan file into the new worktree.
12. Minor: "at the time the check runs" overstated the base SHA. Changed it to "base SHA in the event payload."
13. Minor: the direct-flow retry advice would stack a second release commit. Changed it to reset the failed local release commit before retrying.
14. Minor: commit-mode coverage omitted a non-canonical version and a `release: v<version>-extra` subject. Added both tests.
15. Minor: `workflow_dispatch` refs must be branches or tags, not arbitrary SHAs, and dispatch is not a recovery path. Fixed the wording.

The loop stopped at Round 3 per the skill's stop rule. All Critical and Important findings were applied. No Round 4 was run.
