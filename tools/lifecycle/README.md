# Lifecycle contract tooling

This folder is a self-contained implementation of the lifecycle-contract
proposal in `brainstorming/lifecycle-core-failure-model-proposal.md`. It is
generic tooling plus a small example lifecycle; it is not the plugin
migration.

## What is here

- `lifecycle_core/spec.py`: the action, invariant, state-field, and fault
  registry. Every action carries source states, target state, guards, effects,
  durable fields, fault hooks, negative tests, the code handler, and a TLA+
  ID.
- `lifecycle_core/predicates.py`: the restricted predicate DSL. One AST
  compiles to a Python predicate and a TLA+ expression. Function calls,
  subscripts, loops, lambdas, conditional expressions, true division, and
  other unsupported syntax are rejected with a clear error.
- `lifecycle_core/engine.py`: runtime dispatcher with icontract
  preconditions/postconditions, a durable intent/outcome ledger, Unknown
  outcome blocking, and post-transition invariant checks.
- `lifecycle_core/faults.py`: the fault-injecting fake Kubernetes and
  filesystem gateway. Faults are explicit arguments so Hypothesis can shrink a
  failing sequence.
- `lifecycle_core/machine.py`: the transitions state graph and the Hypothesis
  `RuleBasedStateMachine` generated from the registry.
- `lifecycle_core/tla_generator.py`: generates `spec/Lifecycle.tla` and
  `spec/Lifecycle.cfg`.
- `lifecycle_core/checker.py`: the CI gate. It checks code guards, durable
  fields, named negative tests, fault hooks, TLA+ declarations, generated-TLA
  drift, and destructive imports outside this folder.
- `lifecycle_core/import_guard.py`: static import/call scan plus a runtime
  callable guard.
- `lifecycle_core/tla_tools.py`: real TLC, Apalache, tlapy, and crosshair
  adapters. A missing tool raises `MissingToolError`; a checker failure raises
  `ModelCheckError`; no adapter reports a pass it did not observe.
- `lifecycle_core/trace_validate.py`: replays recorded lifecycle traces against
  the registry and generated TLA+ action IDs.
- `spec/KubernetesEnv.tla` and `spec/FilesystemEnv.tla`: hand-written
  adversarial environment models (lost create responses, asynchronous
  deletion, PVC UID reuse, metadata and archive failures, DNS answer sets,
  lingering pods).
- `spec/Lifecycle.tla` and `spec/Lifecycle.cfg`: generated artifacts. They are
  checked in for review and drift-checked by the gate.

## Setup

The tooling is a separate project. It does not change root packaging.

```bash
cd tools/lifecycle
uv venv .venv --python 3.12
uv pip install --python .venv/bin/python -e ".[test]"
```

`icontract-hypothesis` is deliberately not installed. Release 1.1.7 registers
a Hypothesis entry point that calls the removed
`hypothesis.internal.reflection.extract_lambda_source`, which breaks every
`hypothesis` import. The tooling uses `icontract` directly and Hypothesis
stateful testing directly.

## Tests

```bash
cd tools/lifecycle
.venv/bin/python -m deal lint lifecycle_core
.venv/bin/python -m pytest
```

The adapter tests run TLC and Apalache for real. If those tools are not
installed, the tests fail with an instruction instead of skipping silently.

## Generate and check

From the repository root:

```bash
tools/lifecycle/.venv/bin/python tools/generate_lifecycle_tla.py
tools/lifecycle/.venv/bin/python tools/generate_lifecycle_tla.py --check
tools/lifecycle/.venv/bin/python tools/check_lifecycle_contract.py
```

## Model checkers

```bash
cd tools/lifecycle
./install_model_checkers.sh --with-apalache
.venv/bin/python -m pytest tests/test_adapters.py
```

The TLC jar is `tla2tools.jar` 1.7.4. Apalache is 0.63.0. Both need a Java
runtime on PATH. Downloads go to `tools/lifecycle/.tools/`, which is
gitignored.

`tlapy` is not installable as a real parser from PyPI: release 0.0.0 is an
empty placeholder package with no parser API. `TlapyAdapter` raises
`MissingToolError` with that explanation. The contract checker uses its own
TLA+ declaration scanner for the ID and variable checks, so the gate does not
depend on tlapy. The adapter never fakes a parse.
