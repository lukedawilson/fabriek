# Unit 15 NFR Requirements Plan - Kubernetes/AKS External Backend Plugin

**Stage**: CONSTRUCTION / NFR Requirements

**Status**: APPROVED (2026-12-07T21:19:41Z). User: "approve and continue". Q-NFR1 to Q-NFR6 answered A; artifacts generated and approved.

**Inputs**

- Requirements: `aidlc-docs/inception/requirements/unit-15-requirements.md`
- Application Design: `aidlc-docs/inception/application-design/`
- Functional Design: `aidlc-docs/construction/unit-15/functional-design/`
- Reuse Analysis: `aidlc-docs/construction/unit-15/reuse-analysis.md`
- Execution plan: `aidlc-docs/inception/plans/execution-plan.md`

## Scope

Unit 15 is a private, client-owned Kubernetes/AKS backend plugin. It runs as a
separate distribution that depends on `fabriek` only for the public
`fabriek.plugin` contract. The local operator process owns pipeline
orchestration, the run store, fanout grouping, and the view model. The plugin
owns the Kubernetes client, credentials, workspace PVC, Jobs, logs, egress
resources, cancellation, and cleanup.

NFR Design is skipped by the approved execution plan. Infrastructure Design is
executed separately because the plugin introduces real Kubernetes resources,
storage classes, namespaces, RBAC, and AKS release evidence. NFR Requirements
therefore turns NFR-15.1 through NFR-15.16 into concrete decisions that
Infrastructure Design and Code Generation will implement and verify.

## NFR Requirements Checklist

- [x] Q-NFR1 answered: timeout and performance policy
- [x] Q-NFR2 answered: namespace, service account, and RBAC ownership
- [x] Q-NFR3 answered: observability, log retention, and redaction
- [x] Q-NFR4 answered: test evidence and CI placement
- [x] Q-NFR5 answered: dependency and version policy
- [x] Q-NFR6 answered: security and resiliency scope
- [x] NFR requirements artifact generated
- [x] Tech stack decisions artifact generated
- [x] Security, resiliency, and PBT compliance recorded
- [x] NFR Requirements approval gate presented

## Context Questions

### Q-NFR1. What timeout and performance policy applies?

The Functional Design defines a `Timeouts` value, but it does not fix the
defaults or state whether CI enforces a wall-clock gate.

A) Use operator-overridable plugin defaults: prepare, transfer, and provision
30 minutes; execute uses the request timeout with a 60-minute fallback; log
idle 2 minutes; cancel and cleanup 2 minutes; orphan recovery 10 minutes.
Record kind and AKS durations in release evidence, investigate a regression
above 2x the recorded baseline, and do not add a CI wall-clock gate.
(Recommended)

B) Use only Kubernetes `activeDeadlineSeconds` values, with no plugin defaults
and no performance evidence.

C) Use 5-minute defaults for every operation and fail after that.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Operator-overridable plugin defaults: prepare, transfer, and provision 30 minutes; execute uses the request timeout with a 60-minute fallback; log idle 2 minutes; cancel and cleanup 2 minutes; orphan recovery 10 minutes. Record kind and AKS durations in release evidence, investigate a regression above 2x the recorded baseline, and do not add a CI wall-clock gate.

### Q-NFR2. Who owns the namespace, service account, and RBAC?

The plugin must use namespace-scoped permissions and must never require
cluster-admin or cluster-wide Secret access.

A) The operator pre-provisions the namespace, service account, RBAC, storage
class, and egress proxy prerequisites. The plugin validates them and fails
loudly when they are absent. The plugin never creates cluster-scoped resources
or RBAC. (Recommended)

B) The plugin creates the namespace, service account, and RBAC on demand.

C) The plugin uses the default service account and cluster-admin.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. The operator pre-provisions the namespace, service account, RBAC, storage class, and egress proxy prerequisites. The plugin validates them and fails loudly when they are absent. The plugin never creates cluster-scoped resources or RBAC.

### Q-NFR3. What observability, log retention, and redaction policy applies?

A) Emit ordered lifecycle and execution events through the public `LogEvent`
stream, retain the final log in the local run output, and emit structured core
events for plugin load and session operations. Redact credentials and
environment values in the plugin before emission; core logs configuration key
names and presence, never values. Add no metrics endpoint, tracing service, or
second UI. (Recommended)

B) Add Prometheus metrics and OpenTelemetry traces alongside the log stream.

C) Do not retain logs after the Job completes.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Emit ordered lifecycle and execution events through the public LogEvent stream, retain the final log in the local run output, and emit structured core events for plugin load and session operations. Redact credentials and environment values in the plugin before emission; core logs configuration key names and presence, never values. Add no metrics endpoint, tracing service, or second UI.

### Q-NFR4. Where does each test tier run?

A) Fake-client unit tests run in normal CI. Kind integration runs in a separate
CI job with no cloud credential. The real AKS smoke and two-child private-repo
fanout are recorded manual release evidence. The plugin repository adapts the
existing `/qa-regression` command for the kind phase. (Recommended)

B) Run the real AKS smoke and two-child fanout on every pull request.

C) Run fake-client unit tests only.

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Fake-client unit tests run in normal CI. Kind integration runs in a separate CI job with no cloud credential. The real AKS smoke and two-child private-repo fanout are recorded manual release evidence. The plugin repository adapts the existing /qa-regression command for the kind phase.

### Q-NFR5. What dependency and version policy applies?

The public plugin API is the embedded `fabriek.plugin` module inside the main
Fabriek distribution. There is no separate public plugin-api distribution in
this unit.

A) The plugin pins its Kubernetes client version, requires Python 3.12 or
newer, supports Fabriek 2.x and the embedded `fabriek.plugin` API major
version 1 across supported Fabriek minors, and adds no other runtime
dependency. It declares the supported Fabriek range and refuses an
incompatible host at load time. (Recommended)

B) Use broad, unpinned dependency ranges and resolve compatibility at runtime.

C) Defer all dependency and version decisions to release time.

D) Other (please describe after [Answer]: tag below)

[Answer]: A, with one correction: the public plugin API is the embedded fabriek.plugin module, not a separate distribution or a public plugin API 1.x package. The plugin pins its Kubernetes client version, requires Python 3.12 or newer, supports Fabriek 2.x and the embedded fabriek.plugin major version 1 across supported Fabriek minors, adds no other runtime dependency, declares the supported Fabriek range, and refuses an incompatible host at load time.

### Q-NFR6. What are the security and resiliency boundaries?

Unit 15 is a local operator tool with an external cluster execution plane, not
a hosted service.

A) Keep the local operator model. Production HA/DR, backup, multi-zone,
incident-response, and formal change rules are N/A. The plugin still enforces
bounded waits, cancellation, labelled orphan recovery, explicit failure
reporting, no false success, credential redaction, and the required log
stream. (Recommended)

B) Add production HA/DR, backup, multi-zone, and incident response for the
plugin.

C) Defer all resiliency decisions to a later hosted-cloud unit.

D) Other (please describe after [Answer]: tag below)

D) Other (please describe after [Answer]: tag below)

[Answer]: A. Keep the local operator model. Production HA/DR, backup, multi-zone, incident-response, and formal change rules are N/A. The plugin still enforces bounded waits, cancellation, labelled orphan recovery, explicit failure reporting, no false success, credential redaction, and the required log stream.
