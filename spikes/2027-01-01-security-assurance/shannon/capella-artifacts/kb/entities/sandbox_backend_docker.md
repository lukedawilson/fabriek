# Sandbox Backend (Docker)

**Files:** `src/fabriek/backends/docker/backend.py`,
`src/fabriek/backends/docker/{containers,runtime}.py`,
`src/fabriek/core/execution/{boundary,mounts,command,proc,companions}.py`,
`src/fabriek/core/execution/seccomp/__init__.py`

**Criticality:** CRITICAL - this is the security boundary for every
agent-influenced command.

## Role

`DockerBackend` (the only implementation of the `Sandbox` ABC;
`select_backend` is total and always returns it) executes every `terminal`
tool action, command step and sandbox action. `docker_create_payload`
(`backend.py:389`) is the whole posture in one argv:

- `--read-only`, `--cap-drop ALL`, `--network none` (or the per-run internal network)
- `--user <host uid:gid>` + `HOME=/tmp`, `--tmpfs /tmp --tmpfs /root`
- `--memory` / `--cpus` from `resolve_effective_profile`
- `-v` flags from `mount_set_docker_flags` over the **export**, not the repo
- `--security-opt seccomp=<path>` **plus `--cap-add SYS_CHROOT`** when a seccomp
  profile is configured

`create_execution_container` eagerly creates a base export container; step
runs use the profile-keyed pool (`container_profile_key` = sha256 of mount set +
resolved egress policy + companions). `ensure_image` pulls and verifies the
pinned digest (`AE-SBX-007` on mismatch).

## Provision (`setup:` hooks)

`docker_provision_payload` runs the hook in a **one-shot container with
`--network bridge` (egress unrestricted, no proxy), rw rootfs, `--cap-drop ALL`,
the export mounted rw, cache mounts, and the declaring step's env injected as
`--env K=V`.** Provision is treated as trusted install work; note it is the one
path that leaves the sandbox network posture and the egress allowlist.

## Constraints worth remembering

- `is_git_mutation` and `engine/forbidden.py` are *policy conveniences*, not the
  boundary - the container is (docstrings say so explicitly).
- `resolve_sandbox_env` starts from `SANDBOX_ENV_BASE` and adds only declared
  step env, resolved secret refs, and `{export}` expansion - no host env bleed.
- Companions are read-only host mounts at `/companions/<name>` and are never
  part of the export or sync-back.
- Audit records (`append_audit_record`) hash argv + cwd + env *keys* only; the
  container registry is pid + process-start matched for safe reaping.

## Related

- [Egress Boundary](entities/egress_boundary.md)
- [Workspace Export and Sync-back](entities/workspace_export_syncback.md)
- [Sandbox-Escape](vulnerabilities/Sandbox-Escape.md) - [CWE-78](vulnerabilities/CWE-78.md)
