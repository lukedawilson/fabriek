# Lifecycle core failure model - proposal

Status: Proposal for discussion. No code implemented.

## Goal

Make the destructive Kubernetes lifecycle safe by construction, and make the
TLA+ failure model an extraction of the code rather than a separate artifact.

The proposal has three parts:

1. One lifecycle core owns every identity-changing and destructive transition.
2. Actions, guards, and invariants are declared once, in code, in a form that
   can be checked at runtime and extracted into TLA+.
3. A fault-injecting Hypothesis state machine exercises the same declarations
   against a fake Kubernetes API that can lose responses, delay deletion, reuse
   PVC UIDs, and return partial metadata.

The low-level Kubernetes gateway, manifest builders, egress policy primitives,
log framing, pure filesystem helpers, and CLI parsing stay. The stateful
lifecycle core and its tests are replaced.

## Why the previous passes missed the failures

The previous TLA+ models were plan-scoped lock models:

- `099` passed TLA+ by reusing `097` LeaseContention, but explicitly did not
  model the prune recheck for references, run Leases, and Jobs.
- `098` marked TLA+ N/A for new concurrency.
- `100` LocalDeletion had real invariants, but abstracted tar inventory,
  baseline identity, the 64-path chunk, and filesystem races into one observed
  value and one delete action.

The missing failures are all external-environment failures: lost create
responses, asynchronous deletion, pod termination, PVC UID reuse on adoption,
metadata read errors, shared-address egress, and transfer pod cleanup. The fake
gateway returned ideal outcomes, and no check tied a TLA+ action to a code guard
or a negative test.

This proposal makes the environment part of the model and makes the binding
between code and model an enforced contract.

## Architecture

```
plugins/fabriek-kubernetes/src/fabriek_kubernetes/lifecycle/
  spec.py          # ActionSpec, InvariantSpec, state fields
  predicates.py    # restricted predicate DSL, Python and TLA compilation
  contracts.py     # icontract/deal integration
  machine.py       # transitions machine built from spec.py
  engine.py        # runtime dispatcher, durable intent/outcome ledger
  effects.py       # Kubernetes, filesystem, and egress adapters
  faults.py        # fault-injecting fake gateway and proxy
tests/lifecycle/
  test_contracts.py
  test_state_machine.py
  test_fault_matrix.py
tools/
  generate_tla.py
  check_lifecycle_contract.py
  trace_validate.py
spec/
  Lifecycle.tla          # generated from spec.py
  KubernetesEnv.tla      # hand-written environment
  FilesystemEnv.tla      # hand-written environment
```

`spec.py` is the source of truth. `Lifecycle.tla` is generated and checked in
for review; CI regenerates it and fails on drift. The two environment modules
are hand-written because Kubernetes and filesystem semantics are external, not
derived from the Python lifecycle.

## Code-first action and invariant registry

Each lifecycle action is declared once:

```python
@action(
    name="CreateJob",
    from_states=("Prepared", "Executing"),
    to_state="Executing",
    guards=("claim_identity_known", "no_unresolved_job"),
    effects=("create_job",),
    faults=("create_lost", "create_duplicate"),
)
def create_job(ctx: LifecycleContext) -> JobIntent:
    ...
```

Each invariant is declared once:

```python
@invariant(
    name="SingleWriter",
    scope="claim",
    message="at most one logical writer may own a claim",
)
def single_writer(state: LifecycleState) -> bool:
    return at_most_one(state.job_intents, state.pods, state.writers)
```

The registry records, for every action and invariant:

- the state fields read and written;
- the durable ledger columns that survive a crash;
- the guard predicate;
- the external effect and fault hooks;
- the TLA+ action or invariant name.

`engine.py` is the only caller of `effects.py`. An import guard rejects direct
calls to Job, PVC, pod, policy, archive, or transfer mutations outside the
lifecycle package.

## Predicate DSL

Arbitrary Python cannot be translated to TLA+. The proposal uses a deliberately
small predicate DSL for guards and invariants:

- boolean `and`, `or`, `not`;
- equality and ordering;
- membership in finite sets;
- integer arithmetic for epochs, counters, and path counts;
- field access on the lifecycle state;
- no function calls, loops, or side effects.

Each predicate has one AST. The AST compiles to:

- a Python callable used by `icontract`, `deal`, and the runtime dispatcher;
- a TLA+ expression emitted into `Lifecycle.tla`.

A guard or invariant that cannot be expressed in the DSL is allowed only as a
reviewed escape hatch. The escape hatch carries the same contract ID and a
hand-written TLA+ expression; `check_lifecycle_contract.py` fails if the ID is
missing on either side.

This is the "as mechanical as possible" boundary. The common safety invariants
should be in the DSL. Complex environmental facts stay in the hand-written
environment modules.

## Runtime lifecycle owner

The runtime dispatcher does the following for every action:

1. Check the source state and guards.
2. Record the intent and the durable identity fields before the effect.
3. Call the effect through the adapter.
4. Record the observed outcome, including `Unknown` for a lost response.
5. Reconcile `Unknown` outcomes before allowing another write.
6. Check all invariants after the transition.
7. Append the transition to the trace log used by trace validation.

The durable ledger is the crash-recovery source. A crash between intent and
outcome must reconcile the intent; it must not assume the effect failed.

## States and transitions

`transitions` builds the runtime machine from `spec.py`, because its transition
list is introspectable. `python-statemachine` is an acceptable runtime
alternative if the same registry remains the source of truth.

The lifecycle states are deliberately small:

- `Empty`
- `Prepared`
- `Executing`
- `Exported`
- `Transferring`
- `Cleaning`
- `Quarantined`
- `Closed`

External resources carry their own state:

- claim: name, UID, prepared marker, quarantine marker;
- lease: epoch, owner token, held, lost;
- reference: name, owner token, resource version;
- job: intent, handle, role, execution high water, active, succeeded, failed,
  unknown create;
- pod: pending, running, terminating, gone;
- archive and transfer: inventory, complete, deleted, pod gone;
- egress: policy, proxy, policy deletion observed.

## Invariants

The first contract set covers the failures already seen:

- `SingleWriter`: at most one logical writer per claim.
- `KnownClaimIdentity`: adoption and reuse require durable PVC UID, epoch, and
  prepared marker match.
- `NoUnresolvedIntent`: no new execution while a Job intent has an unknown
  create outcome.
- `QuiescentExport`: no export or cleanup while a Job or pod can still write.
- `CompletedCleanup`: a delete is complete only when the resource is observed
  gone, not when the delete call returns.
- `CompleteArchive`: metadata or archive read failure fails closed; no complete
  baseline with omitted entries.
- `GlobalEgress`: only globally routable destinations; loopback, private,
  shared, multicast, transition, and metadata addresses are rejected at dial.
- `FencedMutation`: no destructive mutation after Lease loss; fence before
  delete.
- `StaleOwner`: reference mutations require the current owner token.
- `NoOrphanPolicy`: NetworkPolicy removal waits for Jobs and pods to be gone.

## TLA+ extraction

`tools/generate_tla.py` reads `spec.py` and emits:

- `VARIABLES` from the state fields;
- one TLA+ action per registered action, with source state and DSL guards;
- `Next` and `Spec`;
- one TLA+ invariant per DSL invariant;
- a comment block mapping each generated action and invariant to its Python
  contract ID.

The generated module imports hand-written `KubernetesEnv.tla` and
`FilesystemEnv.tla`. Those modules define the adversarial environment:

- `CreateJob` can return success, failure, or unknown;
- `DeleteJob`, `DeletePod`, `DeletePVC`, and `DeletePolicy` return accepted and
  become `Gone` later;
- a PVC can be recreated under the same name with a new UID;
- metadata reads can fail;
- archive reads can omit entries;
- host resolution can return multiple addresses;
- a transfer pod can linger after deletion is requested.

`tools/check_lifecycle_contract.py` is a CI gate:

- every registered action has a TLA+ action and a code handler;
- every registered invariant has a TLA+ invariant and a Python predicate;
- every state field maps to a durable ledger field or is explicitly transient;
- every destructive effect has at least one fault-injecting test;
- generated `Lifecycle.tla` matches the registry;
- no destructive call exists outside `lifecycle/`.

`tlapy` parses the generated module for the ID mapping check. TLC or Apalache
checks the model. `tools/trace_validate.py` replays Hypothesis and integration
traces against the generated model and reports the first action that is not
allowed by the model.

## Hypothesis executable model

`tests/lifecycle/test_state_machine.py` defines a
`RuleBasedStateMachine` whose rules are generated from the same registry:

- a rule per lifecycle action;
- a precondition when the action is legal;
- a bundle for claims, jobs, pods, policies, and transfers;
- a fault choice for lost create, delayed delete, UID reuse, read error, DNS
  result, and lingering pod;
- an `@invariant` method for every registered invariant;
- `@example` cases for the known failures already found in review.

`icontract-hypothesis` generates property tests from the runtime contracts.
`deal.cases` covers the pure decision predicates. `crosshair` checks pure
helpers such as egress address classification and mode-bit comparison. None of
these replaces the lifecycle state machine; they harden the predicates it uses.

## Tool matrix

| Tool | Use |
| --- | --- |
| `icontract` | Runtime preconditions, postconditions, and class invariants at the lifecycle boundary. |
| `icontract-hypothesis` | Property tests generated from contracts. |
| `deal` | Pure predicate contracts, static checks, and `deal.cases` tests. |
| `hypothesis` stateful | Executable lifecycle model, trace generation, shrinking, and fault injection. |
| `transitions` | Runtime state graph built from the registry; introspectable transitions. |
| `python-statemachine` | Acceptable runtime alternative; the registry remains the source of truth. |
| `crosshair` | Symbolic checks for pure helpers and contract properties. |
| `tlapy` | Parse generated TLA+, check action and invariant IDs, and handle traces. |
| TLC / Apalache | Check the generated lifecycle model plus environment modules. |
| PlusCal | Not used for Python code generation; algorithms can be written in PlusCal when convenient, but the source remains the Python registry. |

## Migration phases

1. Freeze PR #60. Do not add more point fixes.
2. Add `spec.py`, `predicates.py`, `contracts.py`, and
   `check_lifecycle_contract.py` with the invariant set. No behavior change.
3. Add the fault-injecting fake gateway and the Hypothesis state machine.
   Make the known failure traces fail.
4. Implement the lifecycle owner and port prepare/execute. Keep existing
   gateway and manifest code beneath it.
5. Port export, transfer, cleanup, recovery, reset, and abandonment. Enforce
   quiescence and identity checks. Delete the old parallel paths.
6. Generate TLA+, run TLC or Apalache, run trace validation, and make the
   contract gate required in CI.
7. Split the PR: non-destructive backend first, destructive lifecycle second.
   Merge only after the contract and fault gates pass.

## Acceptance criteria

- Every invariant has one DSL predicate, one runtime check, one TLA+ invariant,
  one negative test, and one fault hook.
- Every action has one registry entry, one code handler, one TLA+ action, and
  one Hypothesis rule.
- A removed guard causes a Hypothesis or contract test failure.
- Lost create responses cannot produce a second writer.
- A PVC replacement with a new UID is never adopted or deleted as the old
  claim.
- Export and cleanup refuse while any writer can still write.
- Delete completion is observed, not assumed.
- Metadata and archive errors fail closed.
- Egress accepts only globally routable resolved addresses.
- `check_lifecycle_contract.py`, generated-TLA drift check, TLC/Apalache, the
  Hypothesis state machine, and the full unit-15 suite pass in CI.

## Risks

- The predicate DSL can grow into a language. Keep it to the listed operators
  and use reviewed escape hatches for the rest.
- The environment modules are still hand-written. Review them as part of the
  safety case and keep trace validation in CI.
- Hypothesis can explore a large state space. Use bounded bundles, targeted
  examples, and fault matrices.
- Runtime contracts add overhead. Keep them enabled for destructive paths;
  measure before optimizing.
- The lifecycle rewrite can become a fifth rewrite. Reuse the gateway,
  manifests, egress primitives, log framing, and pure helpers. Replace the
  stateful core, not every file.

## Out of scope

- Proving the Python implementation correct.
- A complete model of the Kubernetes API.
- Replacing the gateway or manifest builders.
- Merging PR #60 as part of this proposal.
