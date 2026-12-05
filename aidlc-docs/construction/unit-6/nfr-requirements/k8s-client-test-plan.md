# Unit 6 - K8s Client Library: Phase 5 Integration Test Plan

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Selection: kubernetes client library for the K8sBackend (NFR-Q1).
Workflow: /software-selection. Working doc: `k8s-client-selection.md` (this dir).
This file mirrors the command's `spikes/<name>-test-plan.md` output; the
selection artifacts live under `aidlc-docs/` because the repo is in
planning-only mode. Note: mirror to `spikes/` during construction if desired.

## Shortlist under test (post Phase 4)

| Candidate | Pinned version | Rationale |
| --- | --- | --- |
| kubernetes (official) | 36.0.3 | Version line maps to cluster k8s 1.36; contains the AKS+kubelogin exec fix (#2604) |
| lightkube | 1.0.2 | Latest (2026-10-31); httpx2-based 1.0 line |
| kr8s | 0.20.15 | Latest release (2026-01-16) |

Cluster: `fabriek-probe` (AKS free tier, k8s 1.36.5, RG fabriek-probe-rg,
eastus), currently stopped; started for this test and stopped again after.

## What the test settles

- C1 (weight 5): exec-credential auth. Each library must authenticate using
  the kubeconfig `az aks get-credentials` produces (exec plugin; az or
  kubelogin as the exec command). No token copy-paste, no env-var fallback.
- C2 (weight 5): list + watch + log streaming primitives work against AKS.
- C7 (weight 4): the call surface is mockable at the network boundary
  (assessed by inspection while writing the tests).

## Test procedure

1. `az aks start` the probe cluster.
2. `az aks get-credentials --file <temp kubeconfig>` (isolated file; do not
   touch the user's real ~/.kube/config with its AWS EKS contexts).
3. Fresh venv in the temp dir; install ONLY the pinned candidate + its deps.
4. Per candidate, run a script that:
   a. loads the kubeconfig from the temp file (KUBECONFIG env var),
   b. `list` pods in the probe namespace,
   c. creates a tiny pod (busybox sleep), watches it to Running,
   d. reads its logs once,
   e. deletes the pod.
5. Record: auth mechanism actually used, time-to-first-list, watch delivery,
   log read, any exceptions, and any base64/exec quirks (kr8s #2206 class).
6. `az aks stop --no-wait` the cluster when all three pass/fail.

## Evidence recorded

Per-candidate results go into `k8s-client-test-results.md` (this dir), with
raw command output trimmed to the signal. Test scripts live in the temp dir
and are cited by name. Findings that change a score update the working doc
before the Phase 5 gate.

## Scoring rule

Paper score stands unless the test contradicts it. A criterion that fails in
practice drops to the observed level, with the failure recorded.
