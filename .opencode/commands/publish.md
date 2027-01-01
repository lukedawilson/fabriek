---
description: Prepare a release pull request - bump version, update changelog, push release/vX.Y.Z, open a PR; merging it triggers release.yml (tests -> attack harness -> tag -> PyPI -> GitHub Release -> worker image). Usage: /publish [--major|--minor|--patch|<version>] [--description "text"]
---

MANDATE: if the release includes any change that requires consumer
pipeline.yaml or agent-prompt edits (verdict vocabulary, step caps, banned
commands, qa prompt sections), the CHANGELOG entry being cut MUST carry a
`### Consumer adoption` subsection naming exactly what consumer repos must
change. publish.py refuses a release whose entry references a
consumer-adoption plan without that subsection (registry:
CONSUMER_ADOPTION_PLANS in tools/publish.py). When a new plan adds consumer
obligations, add its slug to that registry.

MANDATE: release notes describe what changed for CONSUMERS only. Never
include test fixes, docs commits, or internal plumbing (build tooling, CI,
lint, process bookkeeping, dependency pins) as bullets. If a release
contains ONLY such internal changes, the entire entry is the single generic
line "- Security and stability fixes." Always pass the notes to publish.py
with --description; NEVER rely on its git-inferred bullets, which include
internal commits.

!`.venv/bin/python tools/publish.py $ARGUMENTS --prepare --dry-run --description "TBD"`

The dry run output above shows the planned version, the rendered release
notes publish.py would write, the release branch, and any uncommitted files.
It also applies the consumer-adoption gate. The prepare flow refuses to run
from any branch other than `main`, and refuses a local `main` that is not at
`origin/main`; if the dry run reports either, stop and ask the user to fix
the checkout before continuing. Do NOT prepare the release yet. Run the flow
below:

0. Compose candidate notes from the commits since the last tag, dropping
   everything consumer-irrelevant: test fixes, docs commits, internal
   plumbing. If nothing remains, the candidate is the single generic line
   "- Security and stability fixes."

   When the notes need more than one subsection (for example
   `### Consumer adoption`, `### Added`, or `### Fixed`), pass the whole
   section body as one multi-line `--description`, starting with the first
   subsection heading. A single-line description remains one `### Changed`
   bullet.

   Prereleases are explicit canonical versions: `/publish 1.0.0a1`,
   `/publish 1.0.0rc1`. The bump selectors move to the next final version;
   `--major` finalises an `x.0.0` prerelease. To advance `1.0.0a1` to
   `1.0.0a2` or `1.0.0rc1`, pass the explicit version.

1. If the dry run reported uncommitted files, tell the user they are
   excluded from the release commit. The release PR contains only
   pyproject.toml and CHANGELOG.md; do not offer to sweep them in.

2. Ask through the `question` tool whether the user is happy with the
   release notes shown by the dry run: header "Release notes", question
   "Happy with these release notes?", options "Yes, prepare the PR" and
   "No, I want changes". If they want changes, ask what the notes should
   say, then re-run `.venv/bin/python tools/publish.py $ARGUMENTS --prepare
   --dry-run --description "<their text>"` and repeat this step until they
   are happy.

3. Only when the user has confirmed the notes, run the real prepare
   yourself: `.venv/bin/python tools/publish.py $ARGUMENTS --prepare --yes
   --description "<confirmed text>"`. This creates `release/vX.Y.Z`, commits
   only pyproject.toml and CHANGELOG.md, pushes the branch, and opens the
   pull request. Report the PR URL. Do not tag, push a tag, or run gh
   release.

The release happens after the PR merges. Merging `release/vX.Y.Z` into main
triggers release.yml, which runs the test suite, runs the Docker attack harness,
creates the `vX.Y.Z` tag, publishes to PyPI, creates the GitHub
Release, and publishes the worker image at the release version
(`ghcr.io/lukedawilson/fabriek/worker:latest`
and `worker:X.Y.Z`, built from the pyproject version so no image file needs
a manual version bump). There is no local tag and no direct push to main.

If any question cannot be answered, or the dry run reported an error, stop
and report why. Never run the real prepare without the user's confirmation.
publish.py's stdin prompt cannot work here (the session has no stdin), which
is why the question tool is the confirmation path.
