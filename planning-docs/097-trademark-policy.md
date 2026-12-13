# Trademark policy - Plan

> **Status: APPROVED**

**Goal:** Add a short trademark policy for the Fabriek name and logo, so the
permissive source license does not read as a grant of brand rights and forks
and hosted services have clear rules.

**Scope:** One new root file, `TRADEMARK.md`. No code changes. A one-line link
from the README license section is delivered with the license-change plan,
because the README has no license section today.

**Why now:** The planned permissive core license (Apache-2.0) grants
copyright and patent rights only. It grants no trademark rights. Without a
written policy, a fork could use the Fabriek name and logo, and users could
be confused about origin. The policy is the brand lever that stays with the
project when the code is permissive.

## Deliverable

- `TRADEMARK.md` at the repo root. Added in this branch; the file is the
  canonical text and is not duplicated here.
- `README.md` license section links to `TRADEMARK.md` (delivered with the
  license-change plan).
- Optional: a page under `docs/` if the policy should appear on the
  documentation site. The root file is canonical either way.

## Delivered text

`TRADEMARK.md` states that the source license grants no trademark rights, the
descriptive uses that need no permission, the fork rename rule, and the
written-permission rule for hosted services.

## Verification

- The file is ASCII only; `tests/test_repo_ascii.py` passes.
- No em dashes.
- The policy states that the source license grants no trademark rights, the
  descriptive uses that need no permission, the fork rename rule, and the
  written-permission rule for hosted services.
- Owner name confirmed: Luke Wilson. If a company is formed, assign the marks
  to it and update the file.

## Out of scope

- Trademark registration.
- A logo file or brand asset pack.
- Legal review; this is a plain-language policy, not a registration filing.
