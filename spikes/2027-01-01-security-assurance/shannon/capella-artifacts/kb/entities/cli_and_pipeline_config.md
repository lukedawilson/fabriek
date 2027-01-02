# CLI and Pipeline Configuration

**Files:** `src/fabriek/engine/cli.py`, `src/fabriek/core/config.py`,
`src/fabriek/engine/dryrun.py`, `src/fabriek/engine/loaders.py`,
`src/fabriek/engine/onboarding/{init,doctor,checks,upgrade,recipes,templates}.py`

**Criticality:** STANDARD (input-validation layer for every later boundary).

## Role

`cli.py` is the single entrypoint (`fabriek <pipeline> --plan ... --dry-run`,
`init`, `doctor`, `upgrade`, `containers`, `copilot-login`, `claude-login`,
fanout subcommands). `core/config.py` is the pydantic schema: `extra=forbid`
at every level, strict typed sections (`IsolationConfig`, `MountSpec`, `EgressSpec`,
`SecretSpec`, `VerdictSpec`, `Route`).

## Security-relevant validation (grounded)

- `_validate_mount_path` rejects absolute paths, `..` traversal, and any `.git`
  component; the same contract is enforced for `caches:`/`sync_excludes:` and the
  lane allowlist via `_validate_declared_path`.
- `parse_egress_target` / `_validate_egress_target` accept only
  `host`, `host:port`, `[v6]:port`, or `scheme://host[:port]`; malformed entries
  fail at load so `--dry-run` is a true load-and-validate pass.
- `SecretSpec` accepts *locators only* (`from: env|file`, `key`, `json_key`), and
  `json_key` is rejected for the env provider.
- `registry.validate_action_network` / `validate_action_mounts_egress` /
  `validate_action_companions` forbid `network:`, `mounts:`, `egress:` and
  `companions:` on **host-side** built-in actions.

## Constraints

- Config is read host-side from a path the operator names; the pipeline file and
  agent definitions are *tooling* and must be clean relative to `HEAD`
  (`engine/hostboundary.check_tooling_integrity`).
- `isolation.seccomp_profile` accepts a raw host path (opt-in relaxation, see
  [Sandbox-Escape](vulnerabilities/Sandbox-Escape.md)); `bundled:<name>` resolves
  only known packaged profiles.
- `backend: <name>` in the pipeline selects a plugin backend (default `docker`).

## Related

- [Sandbox Backend (Docker)](entities/sandbox_backend_docker.md)
- [Egress Boundary](entities/egress_boundary.md)
- [CWE-22](vulnerabilities/CWE-22.md) - [CWE-78](vulnerabilities/CWE-78.md)
