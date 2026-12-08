# Infrastructure Design Review Profile

## Focus

- Evidence-first claims: every environment, permission, storage, network, and identity assumption has a probe or a named operator prerequisite.
- Identity, RBAC, namespace, service account, and secret boundaries.
- Storage, workspace, export, retention, and deletion behavior.
- NetworkPolicy, egress proxy, DNS, and default-deny behavior.
- Deployment, rollout, rollback, observability, and cleanup.
- Operator prerequisites and failure diagnostics.

## Evidence

- infrastructure-design and deployment-architecture artifacts
- probe and spike evidence
- approved requirements, NFRs, application design, and intent ledger
- execution plan risk rating

## Mandatory checks

- Every cluster capability is supported by a probe, a published version constraint, or a recorded operator prerequisite.
- Every permission is scoped to the smallest resource and namespace.
- Every secret has a source and a non-logging rule.
- Every persistent volume has a lifecycle, backup, and delete rule.
- Every network path has a deny default and an allowed path.
- Every rollout has a rollback and a cleanup path.
- The ledger delta shows no unapproved scope removal.

## Blocking findings

- An unprobed cluster capability treated as fact.
- Cluster-scoped privilege that is not explicitly justified.
- A secret exposed through environment, logs, or an unmanaged file.
- A storage or network assumption that cannot be verified.
- A missing rollback, cleanup, or operator prerequisite.
- A design that removes an approved deployment or data capability without approval.

## Reviewer output

Produce `stage-review-infrastructure-design.md` with an evidence table, a permission matrix, and a network and storage proof list.
