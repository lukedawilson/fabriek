# Remove the Unreleased changelog section - Plan

> **Status: APPROVED**

**Goal:** Remove the `## [Unreleased]` section from `CHANGELOG.md` and make `tools/publish.py` insert each release section immediately before the newest release heading, so `/publish` no longer depends on a scratch section that never drains.

**Size:** Small. One tooling script, its test module, two command files, and one changelog edit. No runtime engine, graph, sandbox, or fanout changes.

**Tech stack:** Python 3.12 standard library (`re`, `argparse`, `pathlib`) in `tools/publish.py`, pytest, and Markdown command files.

## Evidence

`/publish` mandates `--description`, and the description path in `render_changelog` deliberately preserves the Unreleased body. The section therefore never drains. Current facts:

- `tools/publish.py:193` defines `UNRELEASED_HEADING = re.compile(r"(?m)^## \[Unreleased\]\s*\n")`.
- `tools/publish.py:196-232` `render_changelog` searches for that heading at `:207` and raises `CHANGELOG.md has no '## [Unreleased]' heading` at `:209`.
- With a description (`:215-217`), the release content is one `### Changed` bullet and `unreleased_body` is set to the existing body. With no description and a non-empty body (`:218-220`), the body moves into the new section and Unreleased is emptied. The return at `:231-232` writes `## [Unreleased]` back plus the preserved body plus the new release section. The no-description branch is the only draining path.
- `.opencode/commands/publish.md:14-20` mandates that release notes are always passed with `--description` and never inferred from git. The dry run at `:22` and the real prepare at `:55` both pass `--description`. The draining branch is therefore unreachable through the skill.
- `tests/test_publish.py:232-243` `test_description_wins_over_unreleased` pins the preservation: the description replaces the release section, the curated notes survive under Unreleased, and there is exactly one copy. `tests/test_publish.py:245-253` covers the no-description move path.
- The behavior has existed since `tools/publish.py` was introduced in `8eaedc1` (plan 013). Release commits `da85514` (v1.1.0) and `a10ff6c` (v1.2.0) insert the new version section above the previous release and leave the Unreleased block byte-for-byte unchanged.
- GitHub Release notes do not read Unreleased: `.github/workflows/release.yml:196-205` extracts the body with an awk range starting at `## [<version>]`. `pyproject.toml:9` uses `README.md` as the package readme, so packaging is unaffected.
- Live references to Unreleased, excluding `planning-docs/`, `.git`, caches, and virtualenvs: `tools/publish.py` lines 193, 204, 205, 209, 224, 231, and 448; `.opencode/commands/migrate-pipeline.md:24`; and `tests/test_publish.py` lines 34, 240, 241, 253, and 286. No `docs/` or `README.md` reference exists.

The Unreleased block currently occupies `CHANGELOG.md:8-20`, with its trailing blank at `:21` and `## [1.2.0]` at `:22`. The six bullets dispose as follows:

- `CHANGELOG.md:12` (live fanout landing page, long UI detail): covered in shorter form by 1.2.0 at `:26` and 1.1.0 at `:32`; the extra UI detail is also in `docs/cli.md:175` and `:185-186`. Drop as a duplicate.
- `CHANGELOG.md:13` (History and Stats merged into Analytics; `/stats` redirects): shipped, but never recorded in a release section. Commit `7694153` introduced the redirect and is contained by v1.1.0 and v1.2.0. `src/fabriek/viz/server.py:459-460` routes `/stats` to `_stats_redirect`, `:555-557` redirects to `/history`, and the `/history` page is labeled Analytics at `:541` and `src/fabriek/viz/assets/page.html:21`; `docs/cli.md:198` states there is no separate Stats page. The unmerged `e8245c8` implements the same feature separately on the `077-cross-repo-fanout` branch; it is not the shipped implementation. Fold this bullet into 1.1.0.
- `CHANGELOG.md:14` (companion repositories, including the `--dry-run` preflight): covered by 1.0.0 at `:43` and rc4 at `:66`; the preflight detail is in `docs/pipeline.md:254`. Drop as a duplicate.
- `CHANGELOG.md:15` (`rerun_on_resume`): covered by rc4 at `:65` and 1.0.0 at `:42`. Drop as a duplicate.
- `CHANGELOG.md:19` (worktree-isolated runs, fanout mode, `merge_on_conflict` removed): covered by rc3 at `:74` and 1.0.0 at `:41`. Drop as a duplicate.
- `CHANGELOG.md:20` (legacy `agentic-dev-loop` PyPI project retired to `0.3.0`, no stub published): unique. Commit `8345cc9` is contained by v1.0.0, v1.0.0rc1, and v1.0.0a3, but the 1.0.0 section at `:34-47` never mentions the retirement. The bullet was corrected to its current wording by `e4b8478`. Fold this bullet into the 1.0.0 Changed list.

Plan 083 landed after this snapshot and added one Changed entry for the CLI startup-error work. It has no release section (v1.2.0 was tagged before that merge); the user chose to drop it for the next release. See Decision 8.

Removal also exposes an authoring gap. `--description` is currently rendered as one `### Changed` bullet (`tools/publish.py:216`), so a release entry that needs both `### Changed` and `### Consumer adoption` can only be authored in the Unreleased body. But `/publish` mandates `--description`, so after removal there is no clean path to satisfy `enforce_consumer_adoption` (`tools/publish.py:73-87`, registry at `:55-70`) for an entry that references a registered plan slug. The plan closes this by treating a multi-line description as the full section body.

`tools/publish.py` and `CHANGELOG.md` are tooling paths: `src/fabriek/engine/hostboundary.py` sets `TOOLING_DIR_NAMES = ("aidlc-docs", "tools")`, and `fabriek/pipeline.yaml` lists `../CHANGELOG.md` in `additional_files`. A fabriek loop excludes both from its commits, so a human must commit them. `tests/test_publish.py` and the two `.opencode/commands/` files are ordinary paths.

## Files

**Create:** none.

**Modify:**
- `tools/publish.py` (tooling path, human commit): replace `UNRELEASED_HEADING` with `RELEASE_HEADING`; rewrite `render_changelog` at `:196-232`; remove the Unreleased arm from `changelog_source` at `:292-301`; delete the heading and body extraction in `main` at `:446-452`; update the bullet and source computation at `:454-456`; update the `--description` help at `:391-392`; update the `render_changelog` docstring that names Unreleased at `:203-206`.
- `tests/test_publish.py`: remove Unreleased from `CHANGELOG_TMPL` at `:32-40`; drop the `unreleased` parameter and format call in `make_repo` at `:56-63`; replace `test_description_wins_over_unreleased` at `:232-243`, delete `test_unreleased_content_moves_to_new_section` at `:245-253`, and replace `test_missing_unreleased_heading_fails` at `:279-287`; rewrite the six `TestConsumerAdoption` cases at `:365-438` to pass `-m`; update the eight `unreleased=` call sites at `:233`, `:246`, `:369`, `:383`, `:399`, `:407`, `:419`, and `:434`; update the fixture use at `:472`; add the insertion, append, and multi-line body tests described under Tests.
- `.opencode/commands/migrate-pipeline.md:21-24`: replace the "to Unreleased" endpoint with "through the newest release section".
- `.opencode/commands/publish.md`: document that a multi-line `--description` is used as the full section body, so `### Consumer adoption` and other subsections can be authored there. Keep both existing MANDATEs, the one dry-run shell block at `:22`, and the real prepare line at `:54-56` unchanged.
- `CHANGELOG.md` (tooling path, human commit): delete the Unreleased block at `:8-21`; append the line 20 retirement bullet to the 1.0.0 Changed list after the Observability bullet at `:47`; append the line 13 Analytics bullet to the 1.1.0 Changed list after the existing bullet at `:32`.

**Delete:** none.

**Read (context only):**
- `.github/workflows/release.yml:196-205` (the awk extraction that defines which headings are release notes; it must remain untouched).
- `src/fabriek/engine/hostboundary.py` (the tooling path constants that make `tools/` and `CHANGELOG.md` human-commit files).
- `fabriek/pipeline.yaml:7-15` (the `additional_files` block; `../CHANGELOG.md` is at `:14`, which makes `CHANGELOG.md` a tooling path).
- `planning-docs/083-usable-cli-startup-errors.md:260` (the pending instruction to add an Unreleased entry; its entry must be triaged if that unit lands first).
- `tests/test_publish.py:669-695` (`TestPublishCommandFile`, which constrains what may change in `publish.md`).

## Design

### 1. Insert before the first release heading, not at a fixed Unreleased marker

Add `RELEASE_HEADING = re.compile(r"(?m)^## \[")` and insert the new section at the first match:

```python
match = RELEASE_HEADING.search(old)
if match is None:
    head = old.rstrip("\n")
    return (head + "\n\n" if head else "") + new_section
head = old[:match.start()]
if head.strip():
    head = head.rstrip("\n") + "\n\n"
return head + new_section + old[match.start():]
```

The new section is built with a trailing blank line (`f"## [{version}] - {date}\n\n{content}"`, where `content` ends with `\n\n`), so the first old release heading follows with exactly one blank line. If no release heading exists, the section is appended after the intro (title and prose), as the first release. If the file is empty, the section is the whole file. This handles the normal fixture (`# Changelog` followed directly by `## [0.2.0]`), a changelog with intro prose and no releases, and a changelog with leading blank lines.

Rejected: keep a marker heading such as `## [Unreleased]` (defeats the unit and retains the section the user asked to remove); append the new section at the end of the file (reverses the newest-first convention, puts every new release below older releases, and makes the next insertion point ambiguous even though the version-heading extraction would still find it); insert by parsing release dates (dates are not unique and prerelease ordering is not date order).

### 2. Remove the Unreleased source entirely

Delete `UNRELEASED_HEADING`, the heading search and body extraction at `:207-214`, the `elif body.strip()` branch, and `unreleased_body`. `render_changelog` keeps receiving `bullets` for the no-description path.

Change `changelog_source` to:

```python
def changelog_source(description: str | None, bullets: list[str]) -> str:
    if description is not None:
        return "description"
    if bullets:
        return "git history"
    return "none"
```

In `main`, delete the heading check and body extraction at `:446-452`. Compute:

```python
bullets = [] if args.description is not None else git_bullets(root)
source = changelog_source(args.description, bullets)
```

The no-description, no-bullets case now raises from `render_changelog`: `no description given and there is no git history to infer one from; pass --description`. The version-clash check at `:439-445` and `extract_section` at `:266-273` are unchanged. The dry run still prints `Changelog entry: description` or `git history` before rendering.

Rejected: keep `changelog_source`'s third argument and pass an empty string (dead parameter and a misleading signal); make a missing description a parser error (the git-inferred path is still supported for ordinary releases).

### 3. Treat a multi-line description as the full section body

Keep the single-line behavior: a description with no embedded newline becomes one Changed bullet, `### Changed\n\n- <text>\n\n`. A description that contains a newline after stripping is used verbatim as the section body, with exactly one trailing blank line:

```python
desc = description.strip()
content = (desc + "\n\n") if "\n" in desc else f"### Changed\n\n- {desc}\n\n"
enforce_consumer_adoption(content)
```

This lets a caller pass:

```
### Changed

- add the kernel sandbox

### Consumer adoption

- add `env: ENV` to every verdict
```

as one `--description` value. The consumer-adoption gate runs on the same final content in both cases, so a multi-line body that references a registered plan slug without the subsection still fails. A multi-line body is the caller's responsibility to format; the plan deliberately does not parse or rewrite its subsections.

Rejected: add a separate `--adoption` flag (two note sources to combine, more CLI surface, and an ordering question); relax or remove `enforce_consumer_adoption` (consumers lose the protection the gate exists for); keep Unreleased as the only structured-entry path (defeats the unit).

### 4. Delete the Unreleased block and fold its two unique notes into their release sections

Delete `CHANGELOG.md:8-21` so exactly one blank line separates the intro at `:6` from `## [1.2.0]` at `:22`. Append the existing line 20 bullet, verbatim, as the last entry of the 1.0.0 `### Changed` list (after the Observability bullet at `:47`, before the blank line at `:48` and `## [1.0.0rc6]` at `:49`). Append the existing line 13 bullet, verbatim, after the existing 1.1.0 `### Changed` bullet at `:32`, before the blank line at `:33` and `## [1.0.0]` at `:34`. The other four bullets are dropped for the reasons in Evidence. No release is cut and no version changes.

At implementation time, re-read the Unreleased block before deleting it. If plan 083 has landed and added its own entry at `planning-docs/083-usable-cli-startup-errors.md:260`, or if any entry other than the six inventoried above is present, stop and triage that entry into a release section instead of deleting it. The inventory is a snapshot, not permission to discard new content.

Rejected: fold all six bullets into release sections (four are already covered by released sections; the two unique notes are the only ones worth folding); keep the block but stop preserving it (still leaves a dead section and its authoring path); rewrite history to remove the old heading from release commits (unnecessary and destructive).

### 5. Point the migration contract at the newest release

Change `.opencode/commands/migrate-pipeline.md:23-24` from "read every Breaking and Changed entry from 1.0.0a17 to Unreleased" to "read every Breaking and Changed entry from 1.0.0a17 through the newest release section". The `1.0.0a17` start is a historical range reference, not a live heading: `CHANGELOG.md:422-428` consolidates the 1.0.0a1 through 1.0.0a51 prereleases into `## [0.9.0]`. This unit leaves that start unchanged and only moves the endpoint from the removed Unreleased heading to the newest release section.

### 6. Document the multi-line body in the publish command

In `.opencode/commands/publish.md`, after the note-composition step, add: when the notes need more than one subsection (for example `### Consumer adoption`, `### Added`, or `### Fixed`), pass the whole section body as one multi-line `--description`, starting with the first subsection heading; a single-line description remains one `### Changed` bullet. Keep the existing rule that release notes describe consumer changes only, keep the existing `--description "TBD"` dry run, and keep the real prepare line exactly as it is: `tools/publish.py $ARGUMENTS --prepare --yes` must remain for `TestPublishCommandFile`.

Rejected: put the multi-line example in a new shell block (command-file shell blocks run before the agent sees the prompt, and `TestPublishCommandFile` rejects any non-dry-run publish.py line there); add a second command file (the existing `/publish` flow is the only caller).

## Dead code to remove

The dev agent MUST run its own sweep, not only verify the entries below: for every removed symbol, grep for siblings of the same kind (call sites passing the removed parameter, tests, docs, command files, planning references, and scripts). This list is a floor, not the set.

Enumerated from the current tree:

- `tools/publish.py:193`: `UNRELEASED_HEADING` and its use at `:207`, `:446`.
- `tools/publish.py:203-206`: the `render_changelog` docstring sentences about moved or preserved Unreleased content.
- `tools/publish.py:207-214`: the heading search, missing-heading error, body start, next-heading search, body slice, and tail calculation.
- `tools/publish.py:215-217`, `:220`, `:228`: `unreleased_body` assignments and the description-branch preservation.
- `tools/publish.py:218-220`: the `elif body.strip()` move branch.
- `tools/publish.py:224-225`: the old no-description error text that names an empty Unreleased section.
- `tools/publish.py:231-232`: the return that re-emits `## [Unreleased]` and the preserved body.
- `tools/publish.py:292-298`: the `unreleased_body` parameter and the `"unreleased"` source value.
- `tools/publish.py:446-452`: `main`'s heading check and `unreleased_body` extraction.
- `tests/test_publish.py:34-35`: the `## [Unreleased]` fixture lines.
- `tests/test_publish.py:56`, `:63`: the `unreleased` parameter and `CHANGELOG_TMPL.format(unreleased=...)`.
- `tests/test_publish.py:232-243`, `:245-253`, `:279-287`: the preservation, move, and missing-heading tests.
- `tests/test_publish.py:369`, `:383`, `:399`, `:407`, `:419`, `:434`: the six `unreleased=` keyword arguments in `TestConsumerAdoption`.
- `tests/test_publish.py:472`: the `CHANGELOG_TMPL.format(unreleased="")` call.
- `.opencode/commands/migrate-pipeline.md:24`: the word `Unreleased` as a range endpoint.
- `CHANGELOG.md:8-21`: the whole Unreleased block and its trailing blank line.

Sweep commands after the edits, from the repo root:

```bash
grep -rn "UNRELEASED_HEADING\|unreleased_body\|unreleased=" tools/ tests/ src/ docs/ .opencode/
grep -rn "## \[Unreleased\]" --exclude-dir=.git --exclude-dir=__pycache__ --exclude-dir=.venv .
grep -rn '"unreleased"' tools/ tests/
```

The first two must return nothing outside `planning-docs/` (historical plans may mention the old heading and stay untouched). The third must return nothing.

## Assumptions

- Verified: `/publish` always passes `--description`, so the description branch is the only path used by the skill - checked at `.opencode/commands/publish.md:14-20`, `:22`, and `:55-56`.
- Verified: the description branch preserves the Unreleased body and the no-description branch is the only drain - checked at `tools/publish.py:215-220` and `:231-232`.
- Verified: the existing tests pin both behaviors - checked at `tests/test_publish.py:232-243` and `:245-253`.
- Verified: GitHub Release notes never read Unreleased - checked at `.github/workflows/release.yml:196-205`.
- Verified: `pip` packaging uses `README.md`, not `CHANGELOG.md` - checked at `pyproject.toml:9`.
- Verified: the only live source references are the ones enumerated in Evidence and Dead code - checked by repo-wide `grep` on 2026-12-04, excluding `planning-docs/`, `.git`, caches, and virtualenvs.
- Verified: the four duplicate bullets have release-section equivalents - checked against `CHANGELOG.md:26`, `:32`, `:41-43`, and `:65-66`, plus `git tag --contains` and `src/fabriek/viz/server.py:459-461`.
- Verified: the Analytics bullet is a shipped feature with no release-section record: `7694153` introduced the `/stats` redirect and is in v1.1.0 and v1.2.0; `src/fabriek/viz/server.py:459-460` and `:555-557` implement it, and `docs/cli.md:198` documents that there is no separate Stats page. The unmerged `e8245c8` is a separate implementation on the `077-cross-repo-fanout` branch, not the shipped one.
- Verified: the retirement bullet is unique and belongs in 1.0.0 - checked against `git show 8345cc9 --stat`, `git tag --contains 8345cc9`, `git show e4b8478`, and `CHANGELOG.md:34-47`.
- Verified: `tools/publish.py` and `CHANGELOG.md` are tooling paths - checked at `src/fabriek/engine/hostboundary.py` constants and `fabriek/pipeline.yaml:7-15` (`../CHANGELOG.md` is `:14`).
- Verified: `TestPublishCommandFile` constrains only shell-block dry runs and the real prepare string, so adding prose to `publish.md` does not break it - checked at `tests/test_publish.py:681-695`.
- Unverified: none. Every behavior and reference the plan relies on was checked against the tree or git history; the manual dry runs in the Verification plan re-check the assembled result.

## Tests

`tests/test_publish.py` changes:

- Fixture: `CHANGELOG_TMPL` becomes `# Changelog\n\n## [0.2.0] - 2026-10-19\n\n### Added\n\n- test entry\n`. `make_repo` loses the `unreleased` parameter and writes `CHANGELOG_TMPL` directly.
- `test_description_is_inserted_before_newest_release` replaces `test_description_wins_over_unreleased`: run `--minor -m "Ship it"`; assert exit 0, `## [0.3.0]` appears before `## [0.2.0]`, `- Ship it` is in the 0.3.0 section, `## [Unreleased]` is absent from the file, and the version is 0.3.0.
- `test_changelog_without_release_heading_appends_after_intro` replaces `test_missing_unreleased_heading_fails`: overwrite the changelog with `# Changelog\n\nIntro.\n`, commit it, run `--patch -m "First release"`, assert exit 0, the text starts `# Changelog\n\nIntro.\n\n## [0.2.1]`, and the intro is still present.
- Delete `test_unreleased_content_moves_to_new_section`.
- `test_inferred_from_git_history`, `test_dirty_tree_reported_but_not_in_changelog`, `test_existing_changelog_section_refused`, and `test_dry_run_shows_rendered_section` stay, adjusted only through the fixture.
- `test_multiline_description_is_used_as_body`: run `--patch -m` with a string containing `### Changed`, a bullet, `### Consumer adoption`, and a bullet; assert exit 0, the section contains both headings without a leading `- ` on either heading, and the content is not wrapped in an extra `### Changed`.
- `TestConsumerAdoption` cases switch from `unreleased=` to `-m`:
  - `test_marker_without_adoption_section_fails`: `-m "feat: construct plan 031-qa-environmental-verdict.md"`; assert failure, `Consumer adoption` in stderr, version and tags unchanged.
  - `test_marker_with_adoption_section_passes`: pass the multi-line body `### Changed\n\n- feat: construct plan 031-qa-environmental-verdict.md\n\n### Consumer adoption\n\n- qa verdict steps must add `env: ENV` to their verdicts map`; assert success and version 0.2.1.
  - `test_plan_number_reference_without_marker_passes`: `-m "fix: 056 slug matching in the loader"`; dry run passes.
  - `test_no_marker_passes_without_section`: `-m "feat: add kernel sandbox"`; succeeds.
  - `test_dry_run_refuses_violating_entry`: single-line marker; fails with no changes, tags, or commit.
  - `test_dry_run_passes_violation_free_entry`: `-m "feat: add kernel sandbox"`; dry run passes.
- `test_not_a_git_repo_fails` writes `CHANGELOG_TMPL` without `.format(...)`.

All other publish tests, including `TestPrepare`, `TestNoAdd`, `TestGitOps`, `TestArgs`, `TestPublishCommandFile`, and `TestReleaseWorkflow`, keep their assertions. `TestPublishCommandFile` should still pass after the `publish.md` prose addition without modification.

## Verification plan

Run from the repo root with the project virtualenv:

```bash
.venv/bin/python -m pytest tests/test_publish.py -q
.venv/bin/python -m pytest tests/ -q -m "not docker"
.venv/bin/python -m pytest tests/test_repo_ascii.py -q
.venv/bin/python tools/check_no_em_dash.py
git diff --check
```

Grep checks:

```bash
grep -rn "UNRELEASED_HEADING\|unreleased_body\|unreleased=" tools/ tests/ src/ docs/ .opencode/
grep -rn "## \[Unreleased\]" --exclude-dir=.git --exclude-dir=__pycache__ --exclude-dir=.venv .
```

Both must return nothing outside `planning-docs/`. The only `tests/test_publish.py` hits are negative assertions that the heading is absent, and generated `__pycache__` hits are not source. Also confirm `CHANGELOG.md` has no `## [Unreleased]`, that the 1.0.0 section contains the retirement bullet, and that the 1.1.0 section contains the Analytics bullet:

```bash
grep -n "Unreleased" CHANGELOG.md
sed -n '/^## \[1.0.0\]/,/^## \[1.0.0rc6\]/p' CHANGELOG.md | grep -n "agentic-dev-loop"
sed -n '/^## \[1.1.0\]/,/^## \[1.0.0\]/p' CHANGELOG.md | grep -n "History and Stats"
```

Manual dry run of the assembled behavior in a temporary git repo whose `CHANGELOG.md` contains only `# Changelog`, intro prose, and one release section:

```bash
.venv/bin/python tools/publish.py --patch --dry-run -m "TBD"
```

Confirm exit 0, no Unreleased mention, and that the printed release section sits before the old release heading. Repeat with a multi-line `-m` containing `### Changed` and `### Consumer adoption`; confirm both subsections print and the gate passes. A real `--patch` cut is covered by `test_description_is_inserted_before_newest_release`, which runs the full commit and tag flow against the test bare remote; no separate manual real cut is needed.

`release.yml` extraction and PyPI packaging need no runtime probe: neither reads Unreleased, and neither file changes. The final `git diff --stat` must show only the five files listed under Files.

## Out of scope

- Cutting, tagging, or publishing a release, including moving version numbers in `pyproject.toml`.
- Changing the Keep a Changelog shape, the release-note policy, or the consumer-adoption registry.
- Changing `.github/workflows/release.yml`, PyPI packaging, or the README.
- Removing the `tools/deprecate-old/` artifacts or rewriting their history.
- Rewriting historical planning docs that mention Unreleased.
- Adding a new CLI flag, a new command, or a new changelog format.
- Changing `enforce_consumer_adoption` beyond running it on the multi-line body.

## Sequencing

- This is one unit. Implement `tools/publish.py` and `tests/test_publish.py` together (red then green), then update the two command files, then delete the Unreleased block and fold the 1.0.0 and 1.1.0 bullets last, after the tests prove insertion works.
- If plan 083 has landed first, triage its Unreleased entry before deleting the block. If it has not landed, this unit deletes only the six inventoried bullets. Do not leave a new note for a later unit to discover.
- `tools/publish.py` and `CHANGELOG.md` are tooling paths (`src/fabriek/engine/hostboundary.py`; `fabriek/pipeline.yaml:7-15`, with `../CHANGELOG.md` at `:14`). A fabriek loop will not commit them. A human must commit those two files; `tests/test_publish.py` and the two `.opencode/commands/` files may be committed by the loop.
- There is no `trigger-fabriek.sh` at the repo root (checked with `ls`); this unit is implemented directly through the normal edit and test workflow rather than a loop trigger.
- Do not run `/publish` for real as part of this unit. A dry run on the implementation branch is the manual check; the `--prepare` flow is reserved for an actual release.

## Decisions (recorded ready)

1. The release section is inserted before the first `^## [` heading. If no release heading exists, it is appended after the intro.
2. `## [Unreleased]` is removed entirely; no marker or replacement scratch section remains.
3. A single-line `--description` remains one `### Changed` bullet; a multi-line description is used verbatim as the full section body, which is how `### Consumer adoption` is authored.
4. The four duplicate Unreleased bullets are dropped; the unique `agentic-dev-loop` retirement bullet is folded into the 1.0.0 Changed list, and the shipped Analytics bullet is folded into the 1.1.0 Changed list.
5. `migrate-pipeline.md` reads the contract through the newest release section instead of Unreleased.
6. `tools/publish.py` and `CHANGELOG.md` require a human commit; the unit does not cut a release.
7. The consumer-adoption gate and its registry are unchanged; only the content they receive changes.
8. Plan 083 landed after this plan was written and added one Unreleased Changed entry for the CLI startup-error work. The user chose to drop that entry for the next release instead of cutting a 1.2.1 section or folding it into 1.2.0; the next `/publish` description will include it from the commits.

## Review findings (recorded ready)

Round 1, structure reviewer (ses_dbe765bc7ffevIPYoNUNCM9G2l): no Critical or Important. Five Minor findings, all applied.

1. Minor: `fabriek/pipeline.yaml:13-20` did not describe the `additional_files` block. Files and Assumptions now cite `:7-15`, with `../CHANGELOG.md` at `:14`.
2. Minor: the real prepare `--description` is on `publish.md:56`, not `:55`. Evidence now cites `:55-56`.
3. Minor: "replace the two Unreleased-source tests" was wrong because one is deleted. Files now says replace `test_description_wins_over_unreleased` at `:232-243` and delete `test_unreleased_content_moves_to_new_section` at `:245-253`.
4. Minor: the `1.0.0a17` start is also not a live heading. Design 5 now records that `CHANGELOG.md:422-428` consolidates the 1.0.0a1 through 1.0.0a51 prereleases into `0.9.0`, leaves the start unchanged, and only moves the endpoint.
5. Minor: `publish.md` has one shell block, not two. Files now says keep both MANDATEs, the one dry-run shell block at `:22`, and the real prepare line at `:54-56`.

Round 1, assumptions reviewer (ses_dbe765bc8ffem0m3ratbkKTA56): one Critical, no Important or Minor.

1. Critical: `CHANGELOG.md:13` was classified as stale unmerged work. Verified against the tree: `src/fabriek/viz/server.py:459-460` routes `/stats` to `_stats_redirect`, `:555-557` redirects to `/history`, and `:541` labels the `/history` page Analytics; `docs/cli.md:198` states there is no separate Stats page; commit `7694153` is tagged v1.1.0 and v1.2.0. The unmerged `e8245c8` is a second implementation on `077-cross-repo-fanout`, not the shipped one. Dropping the bullet would have removed the only changelog record of a shipped feature. Reclassified as shipped and folded into the 1.1.0 Changed list; Evidence, Design 4, Assumptions, Decisions 4, and the Verification plan updated. The `e8245c8` branch is now recorded as a separate unmerged implementation.

No re-review: the user limited this task to one review round. The Critical fix was self-verified against the cited code before hand-over.
