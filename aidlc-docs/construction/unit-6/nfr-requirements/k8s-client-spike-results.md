# K8s Client Library Selection - Phase 6 Recommendation (Unit 6 NFR)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Date: 2026-11-30. Selection run via the /software-selection workflow (gated; all phases user-approved). Working doc: k8s-client-selection.md. Test evidence: k8s-client-test-results.md.

## Recommendation

**kubernetes (official client-python), pinned to `kubernetes==36.0.3` for the first slice.**

| Candidate | Final score | Verdict |
| --- | --- | --- |
| kubernetes (official) | 176.5 | **SELECTED** |
| lightkube | 175.5 | Strong alternative; fallback if the dependency footprint ever matters |
| kr8s | 170.0 | Excluded until a release supports k8s 1.36+ |

## Rationale

- **Version pairing**: the 36.y.z line maps to k8s 1.36, our probe cluster version, and carries the AKS exec-auth fix (#2604) for our exact stack. It is the only candidate whose supported-version range tracks the cluster line.
- **Proven on the real auth path**: Phase 5 exercised exec-auth against an az-generated kubeconfig; all three candidates passed C1, but only the official client did so with zero API surprises.
- **Ecosystem depth**: SIG API Machinery maintenance, 7.7k stars, ~73M downloads/month; the regression history that exists is fixed within one release.
- **Separation from churn**: lightkube's single maintainer and community vacuum (139 stars) and kr8s's version-support lag are both risks the official client does not carry.

## Mitigations baked into the decision

- Pin the exact version (`==36.0.3`); no floating minor.
- Version-guard test in the K8sBackend, modeled on the existing SDK compat-shim registry (`tests/test_sdk_compat.py` precedent), so a client upgrade outside the tested range fails loudly.
- The K8sBackend is the single seam behind the Sandbox interface: a later swap to lightkube is a one-module change.
- The dependency lands in the optional `[cloud]` extra, not the core install (NFR-Q7).

## Cost

All three candidates are open source (kubernetes Apache-2.0, lightkube MIT, kr8s BSD-3-Clause). $0 licensing cost; this is a dependency decision, not a service purchase.

## Mirror note

The /software-selection output convention names `spikes/` paths; the `spikes/` directory is not writable during the current planning-mode session, so all selection artifacts live under `aidlc-docs/construction/unit-6/nfr-requirements/`. Mirror them into `spikes/` during construction if desired.
