# Unit 15 Component Dependency - Kubernetes/AKS External Backend Plugin

**Status:** GENERATED - AWAITING APPROVAL (2026-12-07)

## Dependency principle

The plugin is a leaf adapter. Dependencies point from the plugin inward to the
public contract, never from Fabriek outward to the plugin. Fabriek core does not
know the plugin exists until an operator lists its `module:Class` ref in
`extensions:`.

The public contract is the only Fabriek surface the plugin may import. The
Kubernetes client is the plugin's own dependency. The Kubernetes API, the
cluster, the registry, and the storage class are runtime dependencies of the
plugin, not Python dependencies of Fabriek.

## Dependency direction

```text
                     +---------------------------+
                     |  fabriek.plugin          |
                     |  public contract only    |
                     +-------------+-------------+
                                   ^
                                   | imports
                                   |
+----------------------------+     |     +---------------------------+
| Fabriek engine             |     |     | fabriek-kubernetes         |
| graph, stages, compose,    |     |     | extension, provider,       |
| registry, fanout, viz      |     |     | session, workspace, jobs,  |
|                            |     |     | logs, egress, recovery     |
| imports fabriek.plugin     |     |     | imports fabriek.plugin     |
| does NOT import the plugin |     |     | does NOT import Fabriek    |
+-------------+--------------+     |     | internals                  |
              |                    |     +-------------+--------------+
              | selects by name    |                   |
              +--------------------+-------------------+
                                   |
                                   | imports
                                   v
                     +---------------------------+
                     |  kubernetes client        |
                     |  pinned in the plugin     |
                     +-------------+-------------+
                                   |
                                   v
                     +---------------------------+
                     |  Kubernetes API server    |
                     |  operator namespace       |
                     +---------------------------+
```

Fabriek composition imports a concrete backend only in `engine.compose` and
`engine.cli` for the built-in Docker adapter. It never imports the external
plugin. The external plugin is imported by the extension loader only after the
operator names it in `extensions:`.

## Layer dependencies inside the plugin

```text
extension
  -> provider
       -> settings, credentials, identity, workspace policy
       -> session
            -> workspace archive, run volume, transfer, export mirror
            -> job runner -> log streamer
            -> egress profiles, proxy installer, network policy
            -> manifest renderer, security context
            -> orphan reaper, recovery ledger
            -> cleanup coordinator
            -> cluster gateway
```

Arrows point from caller to callee. No lower layer imports a higher layer. The
gateway imports the Kubernetes client; no other layer does.

| Layer | Modules | May import | Must not import |
|---|---|---|---|
| Entry | `extension.py` | `provider.py`, `fabriek.plugin` | session internals, gateway, Kubernetes client |
| Provider | `provider.py` | settings, credentials, identity, session, `fabriek.plugin` | engine, core, backends, viz, reporting |
| Session | `session.py` | all run-scoped collaborators, `fabriek.plugin` | engine, core, backends, viz, reporting |
| Configuration | `settings.py`, `credentials.py` | `fabriek.plugin`, stdlib | session, job runner, workspace writer, Kubernetes client |
| Workspace | `workspace/` | `fabriek.plugin` values, identity, gateway port, stdlib | session, provider, engine, core |
| Execution | `execution/` | `fabriek.plugin` values, identity, gateway port, stdlib | session, provider, engine, core |
| Egress | `egress/` | identity, manifest renderer, gateway port, stdlib | session, provider, job runner |
| Rendering | `manifests.py`, `security.py` | `fabriek.plugin` values, identity, stdlib | gateway, Kubernetes client, session |
| Recovery | `recovery.py` | identity, settings, gateway port, stdlib | session, provider, job runner |
| Cleanup | `cleanup.py` | identity, run volume, settings, gateway port | session, provider, job runner |
| Gateway | `cluster/gateway.py` | `kubernetes`, `fabriek.plugin` errors, stdlib | every other plugin module except shared types |
| Operator CLI | `cli.py` | plugin internals, stdlib `argparse` | Fabriek internals, engine, core, viz |

The gateway is intentionally a low-level port. It does not import higher-level
components, so a fake gateway can replace it in tests without importing the
session or job runner.

## Allowed and forbidden imports

| From | Allowed | Forbidden |
|---|---|---|
| `fabriek_kubernetes` production modules | `fabriek.plugin` (including `fabriek.plugin.contract` and `fabriek.plugin.loaders`), its own modules, the standard library, the pinned `kubernetes` client in `cluster/gateway.py` only | `fabriek`, `fabriek.core`, `fabriek.engine`, `fabriek.backends`, `fabriek.viz`, `fabriek.reporting`, any consumer repository module |
| `fabriek.plugin` | Standard library only | Every Fabriek internal package and every third-party package |
| `fabriek.core` | `fabriek.plugin` public values | `fabriek_kubernetes`, `kubernetes`, any Kubernetes manifest or client |
| `fabriek.engine` | `fabriek.core`, `fabriek.plugin`, built-in adapters in `compose.py` and `cli.py` | `fabriek_kubernetes`, `kubernetes`, any Kubernetes manifest or client |
| `fabriek.backends.docker` | `fabriek.core`, `fabriek.plugin` | `fabriek_kubernetes`, `kubernetes` |
| `fabriek.viz` | `fabriek.core.view`, shared run and fanout models | `fabriek_kubernetes`, `kubernetes` |
| Plugin tests | Plugin modules, `fabriek.plugin`, test tools, fake Kubernetes client | Fabriek engine or core internals as a shortcut |

The loader's import audit is a best-effort accidental-coupling guard, not a
security boundary. The plugin is trusted in-process code with the operator's
privileges, as the public contract documents. The forbidden list is a design
rule and a review checkpoint, not a sandbox.

## Forbidden import rules

1. No production module under `fabriek_kubernetes` imports a Fabriek module
   other than `fabriek.plugin`.
2. No module other than `fabriek_kubernetes/cluster/gateway.py` imports
   `kubernetes`, `kubernetes.client`, `kubernetes.config`, `kubernetes.stream`,
   `kubernetes.watch`, or `kubernetes.utils`.
3. No Fabriek module imports `fabriek_kubernetes` or `kubernetes`.
4. No plugin module imports `fabriek.engine.compose`, `fabriek.engine.graph`,
   `fabriek.engine.stages`, `fabriek.engine.registry`, `fabriek.core.backend`,
   `fabriek.core.run`, `fabriek.core.fanout`, `fabriek.core.view`, or
   `fabriek.backends.docker`.
5. No plugin module imports a consumer repository module, a pipeline module, or
   a workspace-resident module. The pipeline is data, not an import surface.
6. No plugin module writes to the Fabriek state database or checkpoint
   database. The plugin's ledger is a separate file under the state dir.
7. No plugin module imports the view, viz, reporting, CLI, or agent runtime
   packages. The plugin has no UI and no LLM client.
8. The gateway does not import the session, job runner, workspace, egress,
   recovery, or cleanup modules. The dependency arrow points inward only.
9. A release check scans `src/fabriek` for `import kubernetes` and
   `from kubernetes` and fails on any match. A companion check scans the plugin
   tree for forbidden Fabriek imports. Both checks are release gates, not
   suggestions.

## Core-side workspace policy handoff

The plugin cannot read `fabriek.core.config`, and the public `PrepareRequest`
does not carry the pipeline's exclusion lists. This design resolves the gap
with one backend-neutral handoff through the existing public metadata channel:

- Fabriek resolves the workspace policy from the already-loaded pipeline
  config. It does not expose a new public class or a new package.
- The policy is a JSON object in
  `BackendOpenRequest.metadata["workspace_policy"]` with `format`,
  `state_dir`, `exclude_paths`, `cache_paths`, `write_paths`, and `steps`.
- The plugin decodes and validates it. It does not parse `pipeline.yaml`, does
  not keep a second exclusion list, and does not infer paths from the ambient
  environment.
- A missing policy for a non-empty workspace is a loud
  `BackendConfigurationError`. The empty temporary workspace used by the public
  conformance seam is the only allowed empty case.

This is the only core-side addition required by unit 15. It is generic
workspace policy, not Kubernetes code: Fabriek gains no Kubernetes import, no
client dependency, no manifest, and no backend-specific branch. The handoff is
recorded as a prerequisite in `application-design.md`. If the installed Fabriek
does not supply it, the plugin refuses to run and names the supported Fabriek
range; it does not silently fall back to copying caches or state into the PVC.

## Python package dependencies

| Package | Dependency | Owner | Rule |
|---|---|---|---|
| `fabriek` | Runtime, public contract only | Fabriek | The plugin declares a compatible range and imports only `fabriek.plugin`. |
| `kubernetes` | Runtime, pinned | Plugin | Only `cluster/gateway.py` imports it. The version is pinned and locked in the plugin repository. |
| Standard library | Runtime | Both | `asyncio`, `dataclasses`, `json`, `pathlib`, `tarfile`, `hashlib`, `importlib.metadata`, `argparse`, `typing`, and similar. No YAML parser is required because the workspace policy is supplied as JSON. |
| Test tools | Test only | Plugin | `pytest`, `hypothesis`, and the fake client. None is a runtime dependency of Fabriek. |

Fabriek adds no new runtime dependency for this unit. The plugin's Kubernetes
client, images, and lock file live in the plugin repository and are versioned
with the plugin.

## Test dependency rules

1. Unit tests use `FakeClusterHarness`, which implements `ClusterGateway`. They
   do not need a live cluster, a kubeconfig, or network access.
2. The fake gateway is a test asset. Production code never imports it, and the
   provider never selects a fake by configuration value.
3. Kind integration tests use the real gateway and a real Kubernetes API. They
   do not mock the gateway; they prove the gateway and manifests against a real
   API server.
4. The AKS smoke test uses the real gateway and the operator kubeconfig. It is
   release evidence, not a unit test.
5. The two-child fanout test launches two real child processes. Each child opens
   its own session. The test does not share a session, a PVC, or a gateway
   between entries.
6. Tests may import plugin internals. Production modules may not import test
   support modules.

## Dependency rules summary

1. Fabriek never depends on the plugin. The plugin depends on `fabriek.plugin`.
2. The public contract never depends on the plugin or on Kubernetes.
3. The Kubernetes client is confined to one gateway module.
4. The plugin never imports Fabriek internals.
5. The plugin never owns orchestration, run state, fanout grouping, or view
   state.
6. The core-side workspace policy handoff is generic, additive, and free of
   Kubernetes code.
7. Docker remains the built-in default and is unaffected by the plugin's
   presence or absence.
