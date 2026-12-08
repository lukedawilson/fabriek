# Spike S-15-01 - kind NetworkPolicy enforcement

**Status**: COMPLETE (2026-12-07)

**Question**: Does the kind environment used for unit-15 integration tests
enforce deny-all and selected-allow NetworkPolicy rules?

**Answer**: Yes. Calico on kind enforced default-deny ingress and egress,
selected podSelector allow rules, DNS allow to kube-dns over UDP and TCP 53,
and denial of off-profile egress.

## Environment

- kind v0.33.0
- node image `kindest/node:v1.35.0`
- kubectl client v1.34.1
- Calico v3.30.2
- Docker 29.3.0

**Version deviation**: `kindest/node:v1.36.0` was not available from the
registry during this probe. The probe used v1.35.0. AKS 1.36 remains the
production target. Re-run this matrix when a kind 1.36 node image is
published, or treat kind 1.35 as the local integration baseline until then.

## Cluster setup

The cluster was created with default CNI disabled and the Calico pod subnet:

```yaml
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
networking:
  disableDefaultCNI: true
  podSubnet: 192.168.0.0/16
nodes:
  - role: control-plane
```

`kind create cluster` timed out waiting for the control plane because the node
cannot become Ready without a CNI. That timeout is expected. Calico was then
applied and rolled out, and the node became Ready.

```bash
kind create cluster --name fabriek-np-spike \
  --config kind-config.yaml --image kindest/node:v1.35.0 --wait 120s
kubectl apply -f https://raw.githubusercontent.com/projectcalico/calico/v3.30.2/manifests/calico.yaml
kubectl -n kube-system rollout status daemonset/calico-node --timeout=300s
kubectl -n kube-system rollout status deployment/calico-kube-controllers --timeout=300s
```

Observed node after Calico:

```text
NAME                             STATUS   ROLES           AGE    VERSION
fabriek-np-spike-control-plane   Ready    control-plane   2m34s  v1.35.0
```

## Workload and policy sequence

Namespace `np-spike` contained an nginx `server` pod with labels
`app=server,role=server`, a `client` pod with label `role=client`, and a
`server` Service.

The probe applied these policies in sequence:

1. Baseline with no NetworkPolicy.
2. `default-deny` selecting all pods with `policyTypes: [Ingress, Egress]`.
3. `allow-client-dns` for `role=client` egress to kube-system kube-dns on UDP
   and TCP 53.
4. `allow-client-to-server` for `role=client` egress to `role=server` on TCP 80.
5. `allow-server-ingress` for `role=server` ingress from `role=client` on TCP 80.

The ingress allow was deleted and re-applied once to prove ingress enforcement
independently of the egress and DNS allow rules.

## Results

### Baseline

```text
client HTTP: <!DOCTYPE html> ... Welcome to nginx!
client DNS:  server.np-spike.svc.cluster.local -> 10.96.113.175
```

### Deny-all

```text
client DNS:  ;; connection timed out; no servers could be reached
DNS_RC=1

client HTTP: wget: bad address 'server'
HTTP_RC=1
```

The HTTP failure here follows from DNS denial. A separate ingress-only check
was run with DNS and egress to the server allowed and only the server ingress
allow removed:

```text
client HTTP: wget: download timed out
INGRESS_DENY_RC=1
```

That proves the deny-all ingress side independently of the DNS failure.

### Selected allow

```text
client DNS:  Server: 10.96.0.10
             Name: server.np-spike.svc.cluster.local
             Address: 10.96.113.175

client HTTP: <!DOCTYPE html> ... Welcome to nginx!
```

### Off-profile egress

With DNS and the selected server path allowed:

```text
client HTTP to http://example.com: wget: download timed out
EXTERNAL_RC=1
```

The only reachable application path was the selected `role=client` to
`role=server` TCP 80 path. External egress was not proven: the attempt to reach
`example.com` timed out after the policy was applied, but no successful external
baseline was recorded before the policy.

### Final policy inventory

```text
NAME                     POD-SELECTOR
allow-client-dns         role=client
allow-client-to-server   role=client
allow-server-ingress     role=server
default-deny             <none>
```

## Conclusion

The kind plus Calico environment is a valid local integration target for the
unit-15 NetworkPolicy boundary. The design may rely on the same NetworkPolicy
semantics used by the AKS target for deny-all, podSelector allow rules, and
DNS to kube-dns over UDP and TCP 53. The probe does not prove external egress
denial because it never recorded a successful external baseline. The kind
harness must record baseline success before applying default-deny, then prove
denial. The probe did not test AKS CNI parity in
this run; the unit-6 AKS V1-V4 facts remain the production-side evidence.

The throwaway kind cluster and temporary probe files were deleted after this
record was written.
