# Files and network

Each step starts with no files and no network. You grant what it needs in
`pipeline.yaml`.

```yaml
steps:
  - name: dev
    agent: dev
    mounts: [{ path: ., mode: rw }]              # the whole repo, writable

  - name: restore
    command: .venv-sandbox/bin/pip install -e ".[dev]"
    mounts: [{ path: ., mode: rw }]
    network: true
    egress: { presets: [package-registries] }    # package hosts only

  - name: review
    agent: review
    mounts: [{ path: ., mode: ro }]              # can read, cannot change
```

## Files

`mounts:` is a list of folders in your repo. Without it, the step sees none of
your files.

| Key | Values | Default |
| --- | --- | --- |
| `path` | A path relative to the repo; `.` for all of it | Required |
| `mode` | `ro` (read) or `rw` (read and write) | `ro` |

You cannot mount an absolute path, `.git`, or anything outside the repo.

To let a step read everything but write to one folder:

```yaml
mounts:
  - { path: ., mode: ro }
  - { path: docs, mode: rw }
```

If you list only a subfolder, the rest of the repo is still visible, read-only.

### How changes get back

A step works on a copy of the worktree. When it finishes, changes under its
`rw` paths are copied back, including deletions. Everything else is discarded.
Caches and `sync_excludes:` are never copied back.

A path that matches `sync_excludes:` is also hidden from the step. If a step's
`artifact:` or `produces:` file matches one, loading the pipeline prints a
warning.

### Reading other repositories

`companions:` gives a step read-only access to another checkout, for example a
shared library:

```yaml
companions:
  platform:
    path: ${WORK}/platform
    description: Request and event types shared by the services

steps:
  - name: dev
    agent: dev
    companions: [platform]      # appears at /companions/platform
```

- `path` can use `${VAR}` or `~`. A relative path starts from the folder that
  holds the pipeline file, and runs happen in a separate worktree, so
  `${VAR}` is more dependable.
- The step sees the whole folder, **including `.git`**. Do not use a checkout
  that contains secrets.
- Brief steps and the `commit` action cannot use companions.
- Every companion must exist when a run or a dry run starts, even if no step
  uses it.

## Network

A step has no network unless you set `network: true`. Then `egress:` lists what
it can reach. With `network: true` and no `egress:`, everything is refused.

| Key | Meaning |
| --- | --- |
| `targets` | Hosts, as `host` or `host:port` |
| `presets` | Named lists. `package-registries` is the only one. |
| `class: browser` | Allow every host, and log each connection |

```yaml
network: true
egress:
  presets: [package-registries]
  targets: [api.stripe.com, "staging.example.com:8443"]
```

`package-registries` covers PyPI, OSV, npm, nodejs.org, NuGet, crates.io, and
GitHub downloads and packages. It includes `github.com` itself.

Requests to other hosts are refused and logged. A program that ignores the
proxy settings has no other route out.

### Reaching a service on your machine

Use `host.docker.internal`, and list it as a target:

```yaml
network: true
egress: { targets: ["host.docker.internal:9000"] }
```

### Install and preparation commands

Dependency installation and build preparation are ordinary command steps.
Declare `network: true` and an `egress:` allowlist on the step (for package
installs, `presets: [package-registries]`). The proxy applies the same
allowlist as any other networked step.
