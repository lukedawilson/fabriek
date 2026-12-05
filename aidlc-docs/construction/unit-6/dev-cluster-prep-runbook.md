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

## Static sandbox and kind apply values

Runs share one statically provisioned `fabriek-sandbox` namespace. The worker
never creates a namespace, ServiceAccount, Role, or RoleBinding at run time, so
the operator provisions the sandbox once with `fabriek cluster apply`:

       fabriek cluster apply \
         --engine-image fabriek-engine:test \
         --run-data-storage-class local-path \
         --run-data-access-mode ReadWriteOnce \
         --tenant-secret alpha=tenant-alpha \
         --tenant-secret beta=tenant-beta

- Kind uses `local-path` with `ReadWriteOnce` on its single node. A real RWX
  cluster must name a class that passed the bind/two-pod mount probe; never
  select a class by name alone.
- Both flags are mandatory. `apply` refuses a missing class or mode before it
  creates any object, and refuses an existing run-data claim whose class or
  access-mode set differs from the requested values (take a backup,
  delete/recreate, restore; it never deletes the claim automatically).
- The control plane creates one `workspace-<run_id>` PVC and one
  `fabriek-<run_id>` NetworkPolicy per run inside `fabriek-sandbox`, both
  labelled `fabriek.io/run-id`. Two runs in the shared namespace keep separate
  PVCs, NetworkPolicies, and pod labels; the NetworkPolicy selector prevents
  cross-run pod traffic.

## Tenant Secrets and the tenant map

The cluster resolves every submitted credential from the authenticated run
tenant's mapped Secret. Prepare one Secret per tenant and label it with the
tenant id:

       kubectl -n fabriek-system create secret generic tenant-alpha \
         --from-literal=OPENAI_API_KEY=... \
         --from-literal=GIT_PAT=...
       kubectl -n fabriek-system label secret tenant-alpha \
         fabriek.io/tenant-id=alpha

       kubectl -n fabriek-system create secret generic tenant-beta \
         --from-literal=OPENAI_API_KEY=...
       kubectl -n fabriek-system label secret tenant-beta \
         fabriek.io/tenant-id=beta

Then map each tenant to its Secret (`--tenant-secret alpha=tenant-alpha`,
`--tenant-secret beta=tenant-beta`) as in the apply command above.

- The map is names only: it is stored in the `fabriek-tenant-map` ConfigMap and
  never contains a value. A submitted locator is the logical
  `tenant/<key>`, never a physical Secret name.
- One distinct Secret per tenant. `apply` rejects a duplicate tenant, a Secret
  mapped to two tenants, an invalid Kubernetes Secret name, and a control-plane
  token Secret, with one `fabriek: ...` line.
- The `fabriek-tenant-secrets` Role grants `get` only on the mapped Secret
  names, and its RoleBinding targets the `fabriek-worker` ServiceAccount. The
  worker never receives every tenant Secret through `envFrom`.
- The canonical map is hashed into the `fabriek.io/tenant-map-hash` pod-template
  annotation on the API and workers. After changing a mapping, confirm both
  Deployments rolled:

       kubectl -n fabriek-system get deploy fabriek-submission-api fabriek-workers \
         -o jsonpath='{range .items[*]}{.metadata.name}{" "}{.spec.template.metadata.annotations.fabriek\.io/tenant-map-hash}{"\n"}{end}'

## Old-run cleanup after the cutover

`apply` creates/replaces but does not prune. After the preserve-everything
backup and scratch restore pass, delete the legacy objects explicitly:

       kubectl delete clusterrole fabriek-worker fabriek-retention
       kubectl delete clusterrolebinding fabriek-worker fabriek-retention
       kubectl -n fabriek-system delete role,rolebinding fabriek-secrets-read

Verify them gone before restoring workloads:

       kubectl get clusterrole,clusterrolebinding | grep -E 'fabriek-(worker|retention)'
       kubectl -n fabriek-system get role,rolebinding | grep fabriek-secrets-read

For each preserved legacy `fabriek-run-<run_id>` namespace, delete the
namespace only after its workspace PVC and pod logs are archived and verified,
then record the retirement marker through the direct-store command:

       fabriek cluster retention --store <runs.sqlite> --mark-legacy-retired <run_id>

An unmarked legacy row fails retention cleanup and remains; it is never resumed
under the new trust model. Delete the old run-data PVC only after the full
backup and scratch restore pass, recreate it with the chosen class, and restore
every byte.

## Live negative checks

Run these with real ServiceAccount tokens before trusting a deployment:

1. Worker identity cannot create or exec a pod in `default`, `fabriek-system`,
   or `kube-system`, and cannot write Namespaces, ServiceAccounts, Roles, or
   RoleBindings.
2. Worker identity cannot list Secrets, cannot get an unmapped tenant Secret,
   and cannot get a control-plane token Secret.
3. Worker identity can create, read, and delete sandbox pods and PVCs and can
   replace the run NetworkPolicy.
4. Tenant alpha resolves through its mapped Secret; tenant beta, an unmapped
   tenant, a wrong tenant label, and a direct physical Secret-name locator all
   fail loudly.
5. Two concurrent runs get distinct PVC and NetworkPolicy names, cannot reach
   each other's pods, and leave no state file in the clone or the commit.
6. Retention for run alpha deletes only alpha's labelled pods, PVCs, and
   NetworkPolicies; run beta and unlabelled sandbox objects remain, and a 403,
   5xx, timeout, or residual resource keeps the store row and run-data for the
   next pass.
7. The deployed viz, driven by two viewer identities, forwards each viewer's
   own bearer token on every list/get/steps/events call and returns only that
   viewer's permitted runs.

## Cluster egress trust boundary (current)

Cluster submissions do not carry egress authority. A submission selects exactly
one operator-published, hostname-based egress profile for the whole run; every
step that declares `egress:` must name the same profile, and a step with no
`egress:` inherits the run profile. A submission cannot supply classes,
presets, targets, raw hosts, ports, IPs, or CIDRs. Local execution keeps its
existing class, preset, target, and built-in profile behavior.

Ownership:
- The submission API owns the per-run NetworkPolicy. It creates exactly one
  policy, `fabriek-run-<hash(run_id)>` in `fabriek-sandbox`, labeled
  `fabriek.io/run-id` and `app.kubernetes.io/managed-by=fabriek-api`, before
  storing the run row, and deletes it before the row on the API delete path.
  Startup reconciles managed policies against store rows and deletes orphans.
- The worker, retention, and test-auth identities have no NetworkPolicy verbs.
  `fabriek-control-plane` gets a namespaced Role in `fabriek-sandbox` with
  create, get, list, delete, and deletecollection only.
- Retention deletes pods and PVCs through the API path and never deletes a
  NetworkPolicy directly.

Proxy namespace and stack:
- Step proxies and the worker proxy live in the static PSA-restricted
  `fabriek-egress` namespace with a token-free ServiceAccount.
- One entry in the operator profile file generates one proxy ConfigMap, one
  Deployment, one headless Service on 3128, and one proxy NetworkPolicy. Proxy
  pods carry `app.kubernetes.io/name=fabriek-egress-proxy` plus the profile
  label; step pods carry only the profile label and never match a proxy policy.
- The worker proxy `fabriek-worker-egress` uses `--allow-public` and a distinct
  name label; its NetworkPolicy allows ingress only from worker pods. The
  worker receives uppercase and lowercase proxy variables and NO_PROXY entries,
  and its generated egress NetworkPolicy allows only DNS, the submission API
  Service, the Kubernetes API Service, and the worker proxy. A client that
  ignores the proxy variables fails closed.
- Proxies are `Recreate`, use an exec loopback readiness probe, run non-root
  read-only with all capabilities dropped and `seccompProfile: RuntimeDefault`.

Apply order and default-deny:
- The static `16-sandbox-egress-deny.yaml` sorts after
  `15-control-plane-ingress.yaml` and before the workload manifests, so a
  normal apply creates the sandbox default-deny before any workload.
- `fabriek cluster apply --egress-profile-file` creates the namespace, config,
  profile config maps, proxy Deployments, Services, and proxy NetworkPolicies;
  waits for proxy readiness (updated replicas available); applies the static
  deny and worker egress policy; then rolls the API and worker and waits.
  Omitting the profile file means an empty profile set and no step proxy stack;
  a supplied file must contain at least one profile.
- Removal is explicit: freeze submissions through maintenance mode, drain or
  cancel active runs, verify no active run or pod uses the profile, remove it
  from the file and apply, delete the old stack, verify absence.

Version and cutover:
- `CURRENT_SUBMISSION_VERSION = 2`; the exact current predicate is
  `submission_version == 2`. Absent, version 1, and unknown future versions are
  read-only history and are never claimed by a version-2 worker; the queue
  claim returns `{"run": null}`, not 409.
- Cutover: enter maintenance mode (reject new submissions, keep serving
  claims, state, heartbeats, cancels, and reads), drain or cancel v1 runs, stop
  API/workers/retention, archive v1 pods/PVCs/workspaces and external state
  with capacity and checksum proof under
  `FABRIEK_CLUSTER_WORKSPACES/legacy-archive/<run_id>/`, delete v1 pods, PVCs,
  and worker-created NetworkPolicies by label and verify absence, run the
  one-off retirement Job to set `legacy_resources_retired=true`, then apply v2
  and start the API and workers.

Audit dependency:
- Proxy `--events -` writes JSONL to stdout and retains a bounded in-memory
  list (1024 events). Durable proxy-log retention is a deployment logging
  concern, not a claimed per-run audit stream.
