# Sandbox-Escape - Container Hardening Regressions

This class covers anything that would let agent-controlled code escape the
intended Docker sandbox or gain capability it was never granted.

**The posture that must hold (`docker_create_payload`, `backend.py:389`):**

| Control | Value |
| --- | --- |
| rootfs | `--read-only` + `--tmpfs /tmp /root` |
| capabilities | `--cap-drop ALL` |
| network | `--network none` (default) or the per-run `--internal` network |
| identity | `--user <host uid:gid>`, `HOME=/tmp` |
| limits | `--memory`, `--cpus` |
| mounts | export root, declared caches, ro companions only |
| seccomp | Docker default, or `isolation.seccomp_profile` |

**Where it is weakened, by design or by configuration:**

- **`--cap-add SYS_CHROOT`** is added whenever *any* seccomp profile is set
  (`if seccomp_profile is not None: ... --cap-add SYS_CHROOT`). A custom profile
  passed as a raw host path therefore always grants a capability the default
  posture drops, not only the bundled Chromium userns profile that needs it.
- `seccomp_profile` accepts any host path (`resolve_seccomp_profile` passes
  non-`bundled:` values through); a permissive profile silently widens the
  syscall surface.
- **The provision container** (`docker_provision_payload`) is `--network bridge`
  with a **writable** rootfs (no `--read-only`) and the export mounted rw; it
  runs the step's `setup:` shell string, so a setup hook is host-adjacent and
  unrestricted in egress.
- **Companions** are read-only host directories mounted at `/companions/<name>`;
  their contents are visible to the agent (intended), and any symlink inside
  them is resolved inside the container.
- **Host-side docker socket access:** the sandbox never mounts
  `/var/run/docker.sock` - the only `-v` flags are export, caches, companions and
  the proxy's two engine modules plus its events file. Any change that mounts
  the socket is a full escape; treat it as a critical regression.
- `fabriek containers --reap` deletes containers from the registry; it is gated
  on name regex + pid start-time match, and labelled-but-unregistered objects are
  surfaced, never auto-reaped - keep that asymmetry.

**What not to do:** do not add `--privileged`, `--cap-add` beyond the single
`SYS_CHROOT` case, a writable rootfs, `--pid=host`, `--network host`, or a new
bind mount outside the export/cache/companion model. Do not treat the
`forbidden.py` deny-list or `is_git_mutation` as containment.
