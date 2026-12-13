# License: Apache-2.0 core with a broad-grant CLA - Plan

> **Status: APPROVED**

**Goal:** Make the Fabriek core, including the built-in Docker backend,
permissive under Apache-2.0, and accept contributions under a broad-grant
Contributor License Agreement. Future commercial work rests on separately
licensed backends.

## Decision

Approved 2026-12-13:

- Core and built-in Docker backend: Apache-2.0.
- Contributions: broad-grant CLA (`CLA.md`). Contributors keep copyright and
  grant the project owner a perpetual, irrevocable, sublicensable license,
  including the right to relicense.
- Trademark: `TRADEMARK.md` (plan 097).
- Control plane: out of scope. The `unit-6-cloud-native` branch stays an
  unmerged PoC; do not merge it without resolving its license first.

This supersedes FR-6.11 (AGPL-3.0 with commercial dual licensing, agreed
2026-11-30) and the licensing section of `planning-docs/068`.

## Why the earlier decision no longer fits

The 2026-11-30 decision assumed the commercial layer was the control plane
and that AGPL network copyleft would protect the hosted service.

Since 2.0.0rc1, a backend is an in-process Python plugin loaded through
`extensions: module:Class` (`src/fabriek/engine/registry.py` and
`src/fabriek/plugin/contract.py`). A proprietary backend imported into the
same process is legally contested as an AGPL combined work, and the network
clause reaches anyone using it over a network. An AGPL core therefore blocks
the proprietary-backend business model. Apache-2.0 removes that constraint:
a proprietary backend can import the core, ship as its own distribution, and
carry its own license.

## Current state before this change

- `LICENSE`: AGPL-3.0; `pyproject.toml`: `license = "AGPL-3.0"`.
- No CLA, no trademark policy, no license section in README, no contribution
  terms in CONTRIBUTING.
- Sole author; no external contributors.
- PyPI: 1.0.0a1 and 1.0.0a2 were Apache-2.0; every release from 1.0.0a3
  through 2.0.0rc6 is AGPL-3.0. Published artifacts keep the license they
  shipped with.

## Deliverables

- [x] `LICENSE`: Apache License 2.0 text.
- [x] `pyproject.toml`: `license = "Apache-2.0"`.
- [x] `README.md`: License section with links to LICENSE, CLA.md, and
  TRADEMARK.md.
- [x] `CONTRIBUTING.md`: license and contribution terms, including CLA
  signing.
- [x] `CLA.md`: broad-grant Contributor License Agreement.
- [x] `TRADEMARK.md`: trademark policy (plan 097).
- [x] AI-DLC records: mark FR-6.11 superseded and append the decision to
  `audit.md` without rewriting the historical decision.
- [x] `CHANGELOG.md`: no entry at PR time; the repository keeps no
  `[Unreleased]` section, so the license change goes into the next release
  section when it is prepared.
- [ ] Release: publish the first Apache-2.0 release (2.0.0 final or a new RC).

## What does not change

- No code changes.
- No dependency changes. Direct dependencies are MIT or permissive. The
  GPLv3+ `bashlex` and LGPLv2 `func_timeout` packages are transitive pip
  dependencies of `openhands-tools`, not vendored code.
- The public backend plugin contract, the Docker backend, and the local
  backend plugin keep their current behavior.
- Historical AGPL releases remain AGPL for their recipients.

## Risks and open items

- A permissive core reintroduces the hosted-fork risk. The moat is
  proprietary backends plus operations, support, and brand, not the code.
- The CLA owner is Luke Wilson personally. If a company will own the project,
  assign the CLA and the trademarks to it and update both files.
- The CLA is jurisdiction-neutral and has not had legal review. Review it
  before the first external contribution. A corporate CLA variant may be
  needed when a company contributes.
- CLA enforcement is manual until a CLA check app is installed on the
  repository. Install one before the first external pull request.
- The `unit-6-cloud-native` branch is AGPL and targets the pre-plugin
  `Sandbox` interface. It is not part of this change.

## Verification

- `tests/test_repo_ascii.py` passes (all new text is ASCII, no em dashes).
- `pyproject.toml` metadata builds with `license = "Apache-2.0"`.
- `LICENSE` is the standard Apache License 2.0 text (201 lines).
- README has no license archaeology: it states the current license only.
- No source file headers claim a license, so no code edits are needed.

## Out of scope

- Licensing the old control-plane branch.
- A proprietary backend package or its commercial terms.
- Trademark registration.
- Changing dependency licenses.
