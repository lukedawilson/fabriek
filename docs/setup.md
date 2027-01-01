# Install

You need Python 3.12 or newer, a Docker engine, and access to an LLM.

## 1. Prerequisites

Install a Docker engine with **Engine API 1.43 or newer** (Engine 24):

| Platform | Options |
| --- | --- |
| **Linux** | Docker Engine, OrbStack, Colima, or podman with Docker compatibility |
| **macOS** | Docker Desktop, OrbStack, or Colima |
| **Windows** | WSL2 with Ubuntu. Turn on Docker Desktop's WSL integration, or run Docker Engine inside the distro. |

On Windows, keep the repo on the WSL filesystem (`~/dev/...`), not under
`/mnt/c`. Mounting a Windows path into a container breaks permissions and is
slow.

Check the engine:

```bash
docker run --rm hello-world
docker version --format '{{.Server.APIVersion}}'   # 1.43 or newer
docker info --format '{{.OSType}}'                 # must print "linux"
```

Then install fabriek with pipx:

```bash
pipx install fabriek
pipx runpip fabriek uninstall -y orjson   # unpatched advisories; fabriek ships a replacement
fabriek --version
```

Use pipx rather than a virtualenv inside your repo. Fabriek refuses to run if
it is installed inside the workspace, because an agent could then change it.

Next: [your first run](first-run.md).

## 2. The dev image

Steps run in a container image. The first run pulls the image your profile
names and checks its digest; a mismatch stops the run. Later runs use the
local copy.

To use a different image:

| How | Scope |
| --- | --- |
| `isolation.image:` in `pipeline.yaml` | This pipeline |
| `FABRIEK_DEV_IMAGE` environment variable | Every run in this shell; overrides everything else |

See [Custom toolchains](toolchains.md) for what an image must contain.

## 3. Check your setup

```bash
fabriek doctor          # check the host and the repo
fabriek doctor --fast   # skip the slower network checks
fabriek doctor --fix    # apply the safe, reversible fixes
```

Doctor reports two kinds of problem. **Hard** failures will stop a run: Docker
is missing or too old, the folder is not a git repo, or it contains a `.env`
file. **Warnings** may not, such as an unset API key. Each one prints its fix.

Fabriek never runs doctor for you.

## 4. Caching

A command preparation step runs every time the pipeline enters it, including
retries. Declare your package manager's download folder as a cache so that it
does not fetch everything again:

```yaml
caches: [.pip-cache]

steps:
  - name: prepare
    command: python -m venv .venv-sandbox && .venv-sandbox/bin/pip install -e ".[dev]"
    timeout: 3600
    network: true
    egress: { presets: [package-registries] }
    env: { PIP_CACHE_DIR: "{export}/.pip-cache" }
    mounts: [{ path: ., mode: rw }]
    rerun_on_resume: true
    on_pass: dev
```

Caches live in `~/.fabriek/state/caches/<name>` and are shared between
repositories that use the same name. An agent that can write to a cache in one
repository can affect another, so give a cache its own name if you do not want
to share it. To clear a cache, delete its folder.

## 5. Troubleshooting

Run `fabriek doctor --fast` first. It names the likely cause and the fix.

- An error with an `AE-SBX` code: see [Error codes](errors.md).
- A credential error: see [LLM providers](llm-providers.md#when-a-login-stops-working).
- "is not tracked in HEAD": commit `fabriek/pipeline.yaml`, then run again.
- "worktree was dirty at run start": the run finished but did not commit. See
  [Known issues](known-issues.md).

To see the full Python traceback, set `FABRIEK_TRACEBACK=1`.

## Upgrade

```bash
fabriek upgrade           # latest release
fabriek upgrade 2.1.2     # a specific version
```

To use another version once, without changing the installed one:

```bash
pipx run --spec "fabriek==2.1.1" fabriek doctor
```

### Upgrading from version 1

Version 2 keeps its state in a new file and ignores version 1 history. The
first run prints a warning with the path of the old file. Delete that file when
you no longer need it:

```bash
rm ~/.fabriek/runs/<pipeline-hash>/loop-checkpoints.sqlite
```
