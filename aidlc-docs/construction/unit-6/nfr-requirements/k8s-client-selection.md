# Software Selection: Kubernetes client library for the K8sBackend (NFR-Q1)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Working document for the /software-selection workflow. Phase-gated; updated per
phase. Held under aidlc-docs/ (AI-DLC artifact location; the command's default
spikes/ output dir is not writable in the current planning mode, so the final
recommendation doc will also land here and be mirrored to spikes/ during
construction if desired).

## Phase 1: Project context and criteria (APPROVED 2026-11-30)

Hard constraints: Python >=3.12; AGPL-3.0-compatible library license; dependency
minimalism (cloud deps behind the [cloud] extra); kubeconfig exec credential plugin
required (AKS auth path); needed operations: CRUD + watch pods/Jobs/PVCs/ConfigMaps/
Secrets/namespaces/NetworkPolicies/Roles/RoleBindings, pod log streaming, pod status
watching, namespace creation with PSA labels; mockable at the network boundary
(mock policy); lock-in lowered by the Sandbox interface seam.

| # | Criterion | Weight |
| --- | --- | --- |
| C1 | Exec credential plugin support (kubeconfig exec) | 5 |
| C2 | Watch + pod log streaming + status polling | 5 |
| C3 | License compatible with an AGPL-3.0 project | 5 |
| C4 | Python 3.12 support, typing, API quality | 4 |
| C5 | Dependency footprint | 4 |
| C6 | Maintenance activity | 4 |
| C7 | Mockability at the network boundary | 4 |
| C8 | Community/ecosystem size and adoption | 3 |
| C9 | Cluster portability (AKS/EKS/GKE) | 3 |
| C10 | Setup complexity | 2 |

Max possible weighted score: 195.

## Phase 2: Longlist (live sources, researched 2026-11-30)

Sources: PyPI project pages, GitHub repos, kubernetes.io client-libraries page,
Google Open Source blog (2026-11-12).

### Scored candidates

**1. kubernetes (official client-python)** - pypi.org/project/kubernetes, github.com/kubernetes-client/python
- v37.0.3 (2026-11-18), Apache-2.0, Python >=3.10, classifiers through 3.14.
- ~73M downloads/month, 7.5k+ GitHub stars (Google Open Source blog, 2026-11-12).
- Exec plugin: implemented (kubernetes/base/config/exec_provider.py; DeepWiki auth page).
- Watch/log: Watch.stream + CoreV1Api.read_namespaced_pod_log; exec via stream module.
- v37 adds native asyncio + shared informers + WebSocket v5 (SIG API Machinery
  modernization, opensource.googleblog.com 2026-11-12).
- Compatibility matrix: 37.y.z targets k8s 1.37; probe cluster is 1.36 (36.y.z
  targets 1.36; both tolerate neighbors with +-).
- Deps: urllib3/requests-class stack; generated client is large (sdist 3.4 MB).
- Scores: C1 5, C2 5, C3 5, C4 5, C5 2, C6 5, C7 4, C8 5, C9 5, C10 4. Weighted 177.

**2. kr8s** - pypi.org/project/kr8s, github.com/kr8s-org/kr8s
- 0.20.15 (2026-01-16), BSD-3-Clause, Python >=3.9.
- ~1.3M downloads/month, ~1.0k stars, 31 contributors, used by dask-kubernetes.
- Sync + async (asyncio and trio); kubectl-style API; no swagger-generated code.
- Auth: kubeconfig + in-cluster lookup order documented; exec-plugin support to
  confirm in Phase 3/5 (docs list kubeconfig loading; exec support unverified yet).
- Watch/log: supported (client.watch, logs with follow).
- Deps: httpx, httpx-ws, anyio, cryptography, pyyaml, python-box, python-jsonpath,
  cachetools, packaging (11 listed).
- Release cadence: no release in ~10 months despite active commits (PyRank health 74).
- Scores: C1 4 (unverified), C2 5, C3 5, C4 5, C5 4, C6 3, C7 4, C8 4, C9 5, C10 5. Weighted 171.

**3. lightkube** - pypi.org/project/lightkube, github.com/gtsystem/lightkube
- 1.0.2 (2026-10-31), MIT, Python >=3.10.
- msgspec-Struct models, per-version model packages (1.22-1.37), sync + async.
- PyPI page states exec IS a supported auth method; legacy auth-provider is not.
  attach/portforward/proxy unsupported (not needed by the K8sBackend).
- Watch/log/exec: supported (client.watch, client.log(follow=True)).
- Deps: httpx2 + lightkube-models (very light).
- Single maintainer (bus factor); releases active through 2026.
- Scores: C1 5, C2 5, C3 5, C4 5, C5 5, C6 3, C7 4, C8 3, C9 5, C10 5. Weighted 177.

**4. kubernetes_asyncio** - github.com/tomplus/kubernetes_asyncio
- Apache-2.0, asyncio fork of the official client (tomplus).
- Exec via official config code inherited; watch/log same surface as official.
- Position weakening: official client v37 now ships native asyncio (see above).
- Single maintainer; heavy deps same as official.
- Scores: C1 5, C2 5, C3 5, C4 4, C5 2, C6 3, C7 4, C8 3, C9 5, C10 4. Weighted 159.

**5. pykube-ng** - github.com/pykube/pykube-ng
- Apache-2.0, requests-based, stable but slower cadence; exec via kubeconfig config
  loading (to verify); watch/log supported.
- Scores: C1 4 (unverified), C2 4, C3 5, C4 4, C5 4, C6 3, C7 4, C8 3, C9 5, C10 4.
  Weighted ~150.

**6. No library: kubectl subprocess wrapper**
- Zero Python deps; kubectl binary handles exec auth, logs, apply.
- Costs: kubectl binary in the worker image, JSON output parsing, subprocess
  lifecycle management (the unit-10 SDK-driver risk class), weak watch ergonomics.
- Scores: C1 5, C2 3, C3 5, C4 3, C5 5, C6 5, C7 3, C8 4, C9 5, C10 2. Weighted 160.

**7. No library: raw HTTP against the K8s REST API**
- Stdlib-only; reimplements exec credential protocol, watch streaming, TLS, all
  resource models. Enormous surface, exactly the unprobed-capability trap the
  EXTSRF rules exist to prevent.
- DEAL-BREAKER: C1 2, C2 2 (weight-5 criteria <=2). Disqualified.

**8. kuber** - github.com/kuber-project/kuber
- DEAL-BREAKER: abandoned (no maintenance for years). Disqualified.

### Pending verification (tail of the official client-libraries page)

- cloudcoil (github.com/cloudcoil/cloudcoil), kubesdk (puzl-cloud), pykorm
  (Frankkkkk/pykorm): listed on kubernetes.io/docs/reference/using-api/
  client-libraries; small adoption; no live-source data collected yet. Expected to
  score low on C6/C8; verified in Phase 3 if they survive to the shortlist.

## Phase 2 gate

APPROVED 2026-11-30 ("Proceed with the top 3"): Phase 3 scoped to kubernetes
official, kr8s, lightkube. Deal-breaker flags: kuber (C6), raw-HTTP (C1+C2)
disqualified.

## Phase 3: Community verification (2026-11-30)

Sources: GitHub repos/issues via `gh api`, websearch (Reddit, HN Algolia, forums).

### 1. kubernetes (official client-python)

- 7,712 stars, 57 open issues, 2,360 commits, pushed 2026-11-30, Apache-2.0.
- Exec-plugin regression history (each fixed within roughly one release):
  - #2595 (2026-05-25): v36.0.0 exec WebSocket auth returned 401 on AKS with
    kubelogin; fixed by PR #2604, shipped in v36.0.3. This is exactly the
    fabriek stack (AKS + exec plugin), and the fix is in the current 36.x line.
  - #2340/#2334 (2025-01): exec-provider auth regression when a specific cluster
    is selected.
  - #2356 (2025-02): EKS exec regression after a shell=True change.
  - #2298 provideClusterInfo (fixed v32.0.1).
- Watch/log regression #2610 fixed in v36.0.3.
- Open typing gap: #2724 / PR #2725 (v37 py.typed __all__).
- v37: native asyncio + shared informers + WebSocket v5 (Google Open Source blog
  2026-11-12). v36 changelog still marked asyncio experimental ("breaking changes
  may be introduced"); asyncio is not required by the sync-first engine.
- Version mapping: 36.y.z targets k8s 1.36 (our probe cluster), 37.y.z targets 1.37.
- Community verdict: default choice with a huge ecosystem; the recurring exec
  regressions contradict "just works", but every one was fixed fast by the SIG
  API Machinery maintainers, and the AKS+kubelogin path is fixed in the line we
  would pin.
- Adjustment: C1 5 -> 4.5. New weighted score 176.5.

### 2. lightkube

- 139 stars, 4 open issues, 335 commits, pushed 2026-10-31, MIT, single
  maintainer (Giuseppe Tribulato; PyPI lists 1 maintainer).
- #107 (2025-10, OPEN): lightkube.models ModuleNotFoundError when the two wheels
  live on separate sys.path entries (Bazel/PEX/zipapp packaging).
- #78: httpx 0.28.x Unauthorized incompatibility (fixed 2025-01); httpx2 migration
  completed in v1.0.0 (2026-08).
- Community presence: Reddit posts are the author's own release announcements
  (2020); one passing HN interop mention. Effectively a community vacuum.
- Adjustment: C6 3 -> 2.5 (vacuum + bus factor 1), C8 3 -> 2. New score 175.5.

### 3. kr8s

- 1,012 stars, 53 open issues, 603 commits, pushed 2026-11-30 (active commits),
  BSD-3-Clause, 31 contributors, 1 PyPI maintainer (Jacob Tomlinson),
  dask-kubernetes depends on it.
- Exec support CONFIRMED by docs.kr8s.org authentication page: Client certificate,
  Token, Exec, OIDC supported; legacy auth-provider not planned.
- Community-reported exec bug: kubernetes-client/python issue #2206 describes kr8s
  assuming exec command output is base64-encoded and failing when it is not.
- Release gap: latest release 0.20.15 = 2026-01-16 (~10 months) despite active
  commits.
- Adjustment: C1 stays 4 (documented support, but known exec edge-case bug),
  C6 3 -> 2.5. New score 170.5.

### 4-6. Remaining candidates

- kubernetes_asyncio: v36.1.0 (2026-06-04), single maintainer; the official v37
  native asyncio obsoletes its reason to exist; documented Windows
  ProactorEventLoop exec caveat. C6 3 -> 2, C8 3 -> 2. New score 157.
- kubectl subprocess wrapper: unchanged 160.
- pykube-ng: unchanged ~150.

### Adjusted ranking

| Rank | Candidate | Phase 2 | Phase 3 | Delta |
| --- | --- | --- | --- | --- |
| 1 | kubernetes (official) | 177 | 176.5 | -0.5 |
| 2 | lightkube | 177 | 175.5 | -1.5 |
| 3 | kr8s | 171 | 170.5 | -0.5 |
| 4 | kubectl wrapper | 160 | 160 | 0 |
| 5 | kubernetes_asyncio | 159 | 157 | -2 |
| 6 | pykube-ng | ~150 | ~150 | 0 |

No community deal-breakers surfaced for the top 3. The official client's exec
regression history is a warning (pin 36.0.3 or newer, which contains the AKS fix),
not a disqualifier. No weight-5 criterion fell to <=2 for any top-3 candidate.

## Phase 3 gate

Community-adjusted scores above. Awaiting user approval before Phase 4
(natural-gap shortlist).

## Phase 5: Integration Test (2026-11-30)

Ran against fabriek-probe (v1.36.5) with an isolated az-generated kubeconfig (exec auth). Full results: k8s-client-test-results.md.

- kubernetes 36.0.3: PASS, zero adaptations (exec auth transparent, watch, logs, delete).
- lightkube 1.0.2: PASS. 1.0 API changes found: watch = Client.watch -> (type, obj) tuples (core.watcher removed); resources/models split; log() returns a generator.
- kr8s 0.20.15: PASS with UserWarning (supports k8s 1.28-1.35, not 1.36.5); sync watch, generator get/logs, ~4.6s version-check overhead on first list.

Adjustments: kr8s C6 2.5 -> 2.0 (170.0). lightkube/kubernetes unchanged. C1 (exec auth) passed for all three: no C1 change.

Updated ranking: kubernetes 176.5 > lightkube 175.5 > kr8s 170.0.

Phase 5 gate: presented (2026-11-30T20:35:00Z).

## Phase 6: Recommendation (2026-11-30)

**SELECTED: kubernetes (official client-python), pinned kubernetes==36.0.3.**

Final scores: kubernetes 176.5 (selected) > lightkube 175.5 (fallback) > kr8s 170.0 (excluded until 1.36+ support) > kubectl wrapper 160 > kubernetes_asyncio 157 > pykube-ng ~150.

Rationale: version pairing (36.y.z = k8s 1.36 = our cluster, carries AKS exec fix #2604); clean Phase 5 pass; ecosystem depth. Mitigations: exact pin, K8sBackend version-guard test (test_sdk_compat.py precedent), single seam for later swap, [cloud] extra.

Recommendation artifact: k8s-client-spike-results.md. All candidates $0 licensing.
