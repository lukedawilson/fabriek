# Unit-6 EXTSRF Probe Runbook

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Executes the five External Surfaces Validation probes required by NFR-6.6
before Functional Design approval. Every probe records its evidence into the
validated-model table in this stage's artifacts (EXTSRF-04).

Probe environment: personal Azure subscription, cluster `fabriek-probe`
(free tier, 1 node, Standard_D2s_v4, Azure CNI + Azure Network Policy
Manager, eastus). Pinned tools: az CLI 2.93.0; cluster Kubernetes version
recorded from `az aks show --query kubernetesVersion`.

## Probe 1: NetworkPolicy semantics and DNS egress

Question the design depends on: does the deny-all NetworkPolicy with a
DNS + CIDR allowlist (the K8sBackend egress model) behave as designed on
AKS with Azure Network Policy Manager?

Steps:

1. Namespace `probe-np`. Deploy an echo server pod (label app=echo, listens
   8080) and a client pod (label app=client) with curl and dnsutils.
2. Apply a deny-all NetworkPolicy selecting app=client: ingress and egress
   both empty ({} selector lists).
3. From client: curl the echo pod IP and service name. Expect failure.
4. From client: resolve example.com. Expect failure (deny-all blocks DNS).
5. Amend the policy: allow egress UDP 53 + TCP 53 to the kube-dns service,
   allow egress TCP 8080 to pods labelled app=echo, allow egress TCP 443 to
   a known external CIDR.
6. Re-check: DNS resolves, echo reachable, external 443 reachable, an
   unrelated destination blocked.

Evidence recorded: whether Azure NPM enforces each rule, the exact DNS
endpoint required in the allowlist (kube-dns ClusterIP vs CoreDNS pod
selector), and any propagation delay.

## Probe 2: ACR mirroring with digest parity

Question: can the cluster pull our digest-pinned GHCR images through an ACR
mirror without digest changes?

Steps:

1. `az acr create` Basic SKU (only when this probe runs, to avoid idle
   billing).
2. `az acr import` a small digest-pinned GHCR image (record source
   repo@digest) into the ACR.
3. Compare the imported manifest digest against the source digest.
4. Attach ACR to the cluster (`az aks update --attach-acr`) and run a pod
   referencing the imported image by digest; verify pull succeeds without an
   imagePullSecret.

Evidence recorded: digest parity yes/no, attach-acr behaviour, whether the
AKS kubelet accepts the ACR without pull secrets.

## Probe 3: Pod ephemeral storage

Question: what ephemeral storage does a step pod get on this node class,
and how do emptyDir size limits behave?

Steps:

1. `kubectl describe node` to capture allocatable ephemeral-storage.
2. Deploy a pod with an emptyDir mount plus `sizeLimit`; write past the
   limit and record the error (eviction or write failure).
3. Deploy a pod with no explicit requests/limits; record the default
   ephemeral-storage request/limit AKS applies (if any).

Evidence recorded: allocatable value, default limits, sizeLimit enforcement
mechanism. Feeds the K8sBackend mount mapping (workspace volume sizing).

## Probe 4: RBAC shape for a scoped worker ServiceAccount

Question: what is the minimal RBAC that lets a worker create and watch
step pods, PVCs, and ConfigMaps inside its namespace, and nothing outside
it?

Steps:

1. Namespace `probe-rbac`. ServiceAccount `worker-sa`.
2. Role granting pods/Jobs/PVCs/ConfigMaps create/get/list/watch/delete
   (and logs on pods) in the namespace; RoleBinding to worker-sa.
3. `kubectl auth can-i --as system:serviceaccount:probe-rbac:worker-sa`
   matrix: allowed in-namespace verbs, denied in other namespaces, denied
   cluster-scoped verbs, denied RoleBinding creation (escalation check).
4. Run one pod with worker-sa and repeat the check from inside the pod
   (validates the service account token path the worker will use).

Evidence recorded: the minimal role rule list that works, plus what AKS
denies by default (cross-namespace, escalation). Feeds the K8sBackend worker
RBAC manifest.

## Probe 5: Pod startup latency

Question: what latency does the pod-per-step model add per step on this
cluster?

Steps:

1. Time pod creation to Ready (kubectl wait) for a small image already
   cached on the node: 3 runs, record min/median.
2. Repeat for an uncached digest-pinned image (pulled from GHCR, then from
   ACR if Probe 2 succeeded): record pull contribution.

Evidence recorded: startup latency numbers; feeds the provision-phase design
(step pod churn cost) and the first-slice performance expectation.

## Probe 2 progress notes (2026-11-30)

- GHCR source facts: publish-image.yml pushes to ghcr.io/lukedawilson/fabriek/ with
  tags dev:latest, dev-dotnet:10.0, dev-dotnet-browser:10.0, dev-rust:1.100; digest-pinned
  references come from docker buildx imagetools inspect output in the workflow.
- GHCR anonymous token flow: GET
  https://ghcr.io/token?scope=repository:lukedawilson/fabriek/dev:pull&service=ghcr.io.
- dev:latest is an OCI image index (multi-arch). GHCR index digest:
  sha256:a988c2f49633ebf99ea9657d2fe61ac9ba2e2a8f7e741f440ab11dc2d43e93b5.
- ACR fabriekprobeacr created (Basic, eastus). az acr import completed: repo dev now
  holds 5 manifests (1 OCI index + 4 child manifests).
- DIGEST PARITY: MATCH. ACR dev:latest resolves to the same index digest as GHCR.
  az CLI 2.93.0 syntax: az acr manifest show --repository does not exist; use
  az acr manifest list-metadata --registry <reg> --name <repo> (preview) and parse
  the JSON with python3 (JMESPath contains() fails on null tags).
- Pending: az aks update --attach-acr fabriekprobeacr (background), then a digest
  pull test in a probe namespace without an imagePullSecret.
