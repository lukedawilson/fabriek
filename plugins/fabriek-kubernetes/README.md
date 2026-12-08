# fabriek-kubernetes

A private execution backend plugin for fabriek. It implements the public
`fabriek.plugin` provider and session contract and runs each prepared step as
one Kubernetes Job in an operator-provided namespace. Fabriek remains the only
orchestrator: it keeps pipeline traversal, retries, verdicts, routing, run
state, fanout grouping, and the view model.

## Installation

Install the plugin in the operator's Python environment from the client's
private registry or a source checkout, using the environment's package tool.

The plugin declares `fabriek>=2.0.0,<3` and pins `kubernetes==36.0.3`. It is
installed and versioned independently from Fabriek. It adds no dependency to
the core `fabriek` distribution.

## Registration

Name the extension explicitly in the pipeline `extensions:` list:

```yaml
extensions:
  - fabriek_kubernetes.extension:KubernetesExtension
```

There is no Python entry-point discovery. The loader audits the module, the
extension calls `registry.add_backend`, and Fabriek accepts the provider only
when the public API major is compatible.

## backend_config

`backend_config` is the only configuration source. Unknown keys fail loudly.

Required keys:

- `kubeconfig` or `kubeconfig_content` (exactly one)
- `namespace`
- `storage_class`
- `image` (digest-pinned)
- `transfer_image` (digest-pinned)

Optional keys: `context`, `workspace_size`, `workspace_mount_path`,
`service_account`, `image_pull_secrets`, `resources`, `timeouts`,
`egress_profile`, `egress_profiles`, `proxy_image`, `proxy_port`,
`workspace_retention`, `commit_archive`, `run_scope`, and `labels`.

Example:

```yaml
backend: kubernetes
backend_config:
  kubeconfig: /home/operator/.kube/config
  context: aks-production
  namespace: fabriek
  storage_class: managed-csi
  image: registry.example.com/step@sha256:<64 hex>
  transfer_image: registry.example.com/transfer@sha256:<64 hex>
  workspace_size: 8Gi
  proxy_image: registry.example.com/egress-proxy@sha256:<64 hex>
  egress_profile: internet
  egress_profiles:
    internet:
      - pypi.org:443
      - files.pythonhosted.org:443
```

## Cluster prerequisites

Before the first run the operator provides:

1. A namespace labelled `pod-security.kubernetes.io/enforce=restricted`.
2. A namespace-scoped service account for Job pods.
3. Namespace-scoped permissions for Jobs, pods, pods/log, pods/exec, PVCs,
   NetworkPolicies, Services, Deployments, ConfigMaps, and Secrets.
4. A storage class that supports the requested `ReadWriteOnce` claim and, when
   growth is required, volume expansion.
5. A NetworkPolicy-capable CNI. A cluster without policy enforcement is not a
   supported deployment.

The plugin reads only the explicit kubeconfig from `backend_config`. It never
reads `KUBECONFIG`, `os.environ`, a worker environment, or a Fabriek
control-plane token.

## Storage and workspace size

Each run gets one `ReadWriteOnce` PVC with `volumeMode: Filesystem`. The request
is the filtered uncompressed workspace estimate plus build headroom, rounded
up, with a 1Gi minimum. An explicit `workspace_size` smaller than the estimate
fails loudly and names both values. Growth requires an expandable storage
class.

The seed excludes `.git`, gitignored paths, declared caches, the state-dir
prefix, and sync-excludes. Export runs before a host-side action that reads the
workspace (`commit`) and again at run end. It applies only the policy's declared
writable paths and never touches `.git`. Every archive member is validated
against the complete operation graph before any workspace file is replaced: a
duplicate path, a path-shape conflict, a symlink cycle, or a hard-link cycle is
a configuration error, and a missing or unavailable hard-link source is an
execution error. A hard link whose source is a regular file outside the
declared write paths now rejects the whole export with a configuration error;
this is a deliberate write-policy tightening.

## Egress profiles

Profiles are named operator configuration. A pipeline selects a profile name
only and never supplies a raw target list. Raw CIDRs, wildcards, loopback,
link-local, private, multicast, unspecified, non-global, cluster-internal
names, the cloud metadata address, NAT64, 6to4, and Teredo ranges are rejected.
DNS names may not end in `.local`, `.internal`, `.svc`, or `.cluster.local`.
One trusted proxy Deployment, Service, ConfigMap, and NetworkPolicy exist per
profile, and one per-run NetworkPolicy allows only DNS and the selected proxy.

The proxy NetworkPolicy permits egress only to public addresses: it excludes
every IPv4 and IPv6 internal, transition, multicast, and metadata range at the
network layer, so a public DNS name that resolves to an internal address is
still blocked. DNS resolution itself is intentionally allowed to kube-dns;
DNS exfiltration through kube-dns remains an accepted residual risk because the
proxy must resolve operator-declared names. The per-run workload NetworkPolicy
forces step traffic through the proxy and cannot reach the internet directly.

### Proxy image contract

`proxy_image` is digest-pinned and must provide:

- `/bin/sh`
- `python3`
- the `fabriek.core.execution.egress_proxy` module

The Deployment runs:

```
/bin/sh -c 'exec python3 -m fabriek.core.execution.egress_proxy   --policy "$FABRIEK_EGRESS_POLICY"   --events /var/run/fabriek/events.jsonl   --host 0.0.0.0 --port "$PROXY_PORT"'
```

`FABRIEK_EGRESS_POLICY` is the canonical allowlist JSON from the mounted
ConfigMap (`/etc/fabriek-egress/policy.json`), and `/var/run/fabriek` is a
writable emptyDir. `doctor` checks the digest pin; a proxy image that cannot run
that entrypoint is a configuration error. Step and provision Jobs receive
`HTTP_PROXY`, `HTTPS_PROXY`, `http_proxy`, `https_proxy`, `NO_PROXY`, and
`no_proxy`; the explicit plugin values win over a same-named step secret key.

## Cleanup and abandonment

`close` deletes run resources only when no Job has started, a successful export
followed the last workspace change, or the operator recorded explicit
abandonment. Otherwise it preserves the entire run resource set and records the
preservation. Preservation is a successful safety outcome, not a cleanup
failure. Proxy resources are profile-scoped and are never deleted by a run.

Abandonment deletes the PVC and ledger only after the ordered teardown of Jobs,
pods, and Secrets succeeds. A failed workload teardown preserves the PVC and
the ledger, and the command reports failure rather than success. A failed
NetworkPolicy deletion also preserves the PVC, and proxy pruning deletes the
NetworkPolicy only after the proxy pods are gone. Maintenance commands acquire
the scope lock before reading the ledger and hold it through cleanup; a live
process or an active Job owns the scope and is refused.

The scope lock is a POSIX advisory lock (`fcntl.flock`) on a persistent file
under the state directory. The descriptor stays open for the scope lifetime and
the OS releases the lock when the process exits, so no dead-owner reclamation is
needed. The plugin never unlinks the lock file. The state directory must live on
a local POSIX filesystem with working advisory locks; network filesystems that
silently ignore advisory locks are unsupported. macOS, Linux, and WSL2 are
supported; native Windows is not.

The plugin-owned operator CLI is a local terminal command. It accepts a JSON
`backend_config` file with `--config` and never imports Fabriek internals:

```
fabriek-kubernetes --config backend.json doctor
fabriek-kubernetes --config backend.json orphans list
fabriek-kubernetes --config backend.json workspace export --scope <scope> --state-dir <dir>
fabriek-kubernetes --config backend.json workspace abandon --scope <scope> --state-dir <dir>
fabriek-kubernetes --config backend.json egress prune
```

`workspace_retention: preserve` keeps the run resource set after a successful
export so an operator can inspect it; the default `delete` follows the cleanup
matrix. `labels` adds operator labels to the run-scoped resources.

`egress prune` considers a profile live when it appears in an existing
NetworkPolicy pod selector or in the configured catalog, and it reports a proxy
stack removed only after a get/list confirms the Deployment, Service,
ConfigMap, and NetworkPolicy are gone. It deletes the Deployment first, waits
for the profile's proxy pods to disappear, then deletes the Service and
ConfigMap, with the NetworkPolicy last; a Service or ConfigMap failure preserves
the NetworkPolicy. A stack without one consistent non-empty
`fabriek.io/profile` label fails closed before any deletion, and a deletion
failure is reported as a failure, never as a removal.

## Troubleshooting

- `BackendAuthenticationError`: the kubeconfig is missing, unreadable, invalid,
  or unreachable. Check the explicit `backend_config` value.
- `BackendConfigurationError`: an unknown key, duplicate kubeconfig source, an
  unpinned image, an invalid name, a too-small workspace, or an unsafe egress
  target.
- `BackendExecutionError`: a Job, pod, log, or transfer operation failed. The
  message names the Job and pod where known.
- A preserved PVC means the workspace may hold unique changes. Export or
  abandon it with the operator CLI before starting new work in the same scope.

## Trust boundary

The plugin is trusted in-process code with the operator's privileges. It is not
sandboxed by Fabriek. Execution pods are isolated by Kubernetes security
controls: restricted Pod Security Standard, non-root, `RuntimeDefault` seccomp,
no privilege escalation, all capabilities dropped, no host paths, and no
service-account token. Credentials never appear in logs, errors, manifests, or
exported files.

## Supported version matrix

| Component | Supported |
| --- | --- |
| fabriek distribution | 2.x |
| Public plugin API | major 1 |
| Plugin release | independent |
| Kubernetes target | 1.35+ (AKS 1.36+ production) |
| Local integration | kind with Calico |

## Extraction checklist

This directory is a temporary in-repo staging package for the dev loop. Before
release, move these to the private repository:

- `plugins/fabriek-kubernetes/pyproject.toml`
- `plugins/fabriek-kubernetes/README.md`
- `plugins/fabriek-kubernetes/src/fabriek_kubernetes/`
- `tests/test_unit15_*.py`
- `tests/support/unit15_fake_gateway.py`
- `tests/support/unit15_helpers.py`

No Fabriek core source file moves. Remove the `sys.path` insertion from
`tests/conftest.py` after extraction.
