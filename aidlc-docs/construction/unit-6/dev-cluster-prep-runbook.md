# Dev cluster prep runbook (unit 6)

> **Status: AKS PROOF OF CONCEPT - COMPLETE AND SUCCESSFUL (2026-12-05).**
> This unit is not a production release. The implementation lives on the
> `loop/fanout/unit-6` branch (PR #3) and will not be deployed or merged.
> See `aidlc-docs/construction/unit-6/PROOF-OF-CONCEPT.md` for the closeout.

Operator-side and host-side. Run this BEFORE starting a loop that needs cluster
access (unit 6 construction, or any later run that exercises K8sBackend). The
loop never provisions infrastructure: it only consumes what this runbook
produces. All commands run on the operator's machine; nothing here enters the
sandbox except the final env value.

## What gets prepared

- A kind cluster on Docker (T2 tests), API server pinned to port 6443 with a
  cert SAN for host.docker.internal so TLS verifies from inside sandboxes.
- The kubeconfig rewritten for sandbox reachability and encoded as a single
  base64 line in the host env file (FABRIEK_KUBECONFIG_B64). The --env file
  parser is strictly KEY=VALUE per line with no multiline values, so base64 is
  the only clean delivery format.

## T2 prep (kind) - one time per machine, cheap to recreate

1. Install kind (one time):

       brew install kind

   The node image is pinned to the 1.36 line (kindest/node:v1.36.4) to mirror
   the AKS probe cluster (1.36.5) that the validated model was established on.
   Bump it deliberately, not via kind's latest default.

2. Check the pinned port is free, then create the cluster:

       lsof -nP -iTCP:6443 -sTCP:LISTEN   # must print nothing

       cat > /tmp/fabriek-kind.yaml <<'EOF'
       kind: Cluster
       apiVersion: kind.x-k8s.io/v1alpha4
       networking:
         apiServerAddress: "127.0.0.1"
         apiServerPort: 6443
         # kindnet does not enforce NetworkPolicy; disable it and install Calico.
         disableDefaultCNI: true
       nodes:
         - role: control-plane
           image: kindest/node:v1.36.4
           kubeadmConfigPatches:
             - |
               kind: ClusterConfiguration
               apiServer:
                 certSANs:
                   - "host.docker.internal"
       EOF

       kind create cluster --name fabriek-dev --config /tmp/fabriek-kind.yaml

2b. Install Calico so the per-run egress policies and the control-plane ingress
   policy are actually enforced:

       kubectl apply -f https://raw.githubusercontent.com/projectcalico/calico/v3.29.0/manifests/calico.yaml
       kubectl --context kind-fabriek-dev -n kube-system rollout status daemonset/calico-node --timeout=300s

   Verify enforcement from a neutral namespace: a pod with unrestricted egress
   in `default` must not reach `fabriek-submission-api.fabriek-system:8080`.

3. Verify reachability FROM a container with TLS verification on (the same
   path the loop's sandboxes use; no -k):

       kubectl --context kind-fabriek-dev config view --raw \
         -o jsonpath='{.clusters[?(@.name=="kind-fabriek-dev")].cluster.certificate-authority-data}' \
         | base64 -d > /tmp/kind-ca.crt

       docker run --rm --add-host=host.docker.internal:host-gateway \
         -v /tmp/kind-ca.crt:/ca.crt:ro curlimages/curl:8.5.0 \
         --cacert /ca.crt https://host.docker.internal:6443/version

   Expected: a JSON version object. An x509 error means the certSANs patch did
   not apply (check the kind config and recreate the cluster).

4. Rewrite the server URL, encode, and append to the env file:

       KUBECONFIG_B64=$(kubectl --context kind-fabriek-dev config view --minify --raw \
         | sed -E 's#(server: https)://127\.0\.0\.1:6443#\1://host.docker.internal:6443#' \
         | base64 | tr -d '\n')

       echo "FABRIEK_KUBECONFIG_B64=$KUBECONFIG_B64" >> ~/.config/fabriek/fabriek.env

   The env file must live outside the workspace (the engine refuses workspace
   .env* files; --env files are held to the same boundary). Use whatever path
   you pass to --env.

5. Start the loop with --env pointing at that file. The k8s-marked T2 tests
   run in the test and qa steps (dev too, for iteration). If the variable is
   absent the k8s-marked tests skip and the run stays green, so a run never
   depends on this cluster existing.

6. Tear down when done (keeps Docker light; recreation is step 2):

       kind delete cluster --name fabriek-dev

## T3 prep (AKS) - for a verification run after `fabriek cluster test-auth` exists

The construction run cannot use this tier: the command that mints the token is
itself built by that run (code-generation plan step 8), and secrets resolve
host-side once at run start, so a run cannot consume a kubeconfig minted by its
own steps. The construction run reports AKS checks UNVERIFIABLE; the next
prepared run closes them.

       az login
       az aks start --resource-group fabriek-probe-rg --name fabriek-probe
       fabriek cluster test-auth    # emits a single-line base64 kubeconfig on stdout

Put that line into FABRIEK_KUBECONFIG_B64 in the env file, and edit the
pipeline egress targets for that run: replace host.docker.internal:6443 with
the cluster API FQDN:443 (az aks show --resource-group fabriek-probe-rg --name
fabriek-probe --query fqdn) plus the ACR endpoint. Target the FQDN, never a
CIDR: the API server's public IP can change across stop/start.

TokenRequest tokens expire (default 1 hour). Re-run test-auth before each AKS
verification run.


## Prepared test namespace (FABRIEK_TEST_NAMESPACE)

The minted `cluster test-auth` identity is namespaced: it cannot read or
create the cluster-scoped Namespace, so tests that need a prepared sandbox
namespace set `FABRIEK_TEST_NAMESPACE` to the same value passed as
`cluster test-auth --namespace` (default `fabriek-test-auth`):

       export FABRIEK_TEST_NAMESPACE=fabriek-test-auth

When the variable is set, the k8s tests run inside that shared namespace and
skip namespace creation and deletion; they still delete their own PVCs, pods,
secrets, and network policies. The operator deletes the shared namespace when
testing is done: no run does it, because a run's minted Role cannot.

The test-auth identity is minted under distinct names
(`fabriek-test-auth`, `fabriek-test-auth-role`, `fabriek-test-auth-binding`),
never the sandbox `fabriek-worker` identity. Re-run `fabriek cluster test-auth`
to re-mint (tokens expire after an hour); an existing namespace and Role are
tolerated on re-mint.
