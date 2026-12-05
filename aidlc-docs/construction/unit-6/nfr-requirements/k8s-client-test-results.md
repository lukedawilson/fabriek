# K8s Client Library Phase 5 Test Results (Unit 6 NFR)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Date: 2026-11-30. Cluster: fabriek-probe (AKS free tier, eastus, v1.36.5). Kubeconfig: isolated file from `az aks get-credentials --file` (exec auth via `az aks get-token`). Namespace: probe-selection. Venv: python3.15, kubernetes==36.0.3, lightkube==1.0.2 (+ lightkube-models==1.37.0.8), kr8s==0.20.15. Test per library: load kubeconfig via KUBECONFIG env, list pods, create busybox pod, watch to Running, read logs, delete pod.

## Results

| Library | Exec auth | List | Watch | Logs | Verdict |
| --- | --- | --- | --- | --- | --- |
| kubernetes 36.0.3 | PASS | 0.43 s | PASS (ADDED/MODIFIED to Running) | PASS (bytes) | PASS, zero adaptations |
| lightkube 1.0.2 | PASS | 0.47 s | PASS (0.76 s to Running) | PASS (generator) | PASS, 1.0 API changes |
| kr8s 0.20.15 | PASS | 4.62 s (version check) | PASS (0.79 s to Running) | PASS (generator) | PASS with version warning |

## Findings

1. **kubernetes 36.0.3**: clean run. exec_provider handled the az-generated kubeconfig transparently. `watch.Watch` streams dict events; logs via `read_namespaced_pod_log`. The 36.y.z line matches cluster 1.36 and contains the AKS exec fix (#2604).

2. **lightkube 1.0.2**: breaking API from the pre-1.0 line. `lightkube.core.watcher` is gone; watch is `Client.watch(res, namespace=)` yielding `(event_type, obj)` tuples. Resources import from `lightkube.resources.core_v1` (descriptor+model), models from `lightkube.models.core_v1`. `client.log()` returns a generator of lines. Exec auth transparent.

3. **kr8s 0.20.15**: emitted `UserWarning: Kubernetes version v1.36.5 is not supported. Supported versions for kr8s 0.20.15 are 1.28 to 1.35.` (release lag: 0.20.15 predates k8s 1.36). API: `kr8s.get()` returns a generator; `APIObject` does not take name/namespace kwargs (go in the dict); `pod.watch()` is a SYNC generator of `(type, Pod)` (not async); `pod.logs()` returns a generator. First list call carries ~4.6 s server-version-check overhead. Exec auth transparent.

## Score adjustments

Rule: paper score stands unless contradicted.

- kr8s C6 2.5 -> 2.0: the supported-version gap corroborates the release-lag penalty. Total 170.0.
- lightkube: unchanged (API rework is documented, the 1.0 API is coherent). 175.5.
- kubernetes: unchanged. 176.5.
- C1 (exec auth), the decisive criterion: all three passed against the real az-generated kubeconfig. No C1 change for any candidate.

## Updated ranking

kubernetes 176.5 > lightkube 175.5 > kr8s 170.0 (kubectl wrapper 160, kubernetes_asyncio 157, pykube-ng ~150).

Cluster stopped after the tests (az aks stop --no-wait).
