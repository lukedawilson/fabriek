# Custom toolchains

Fabriek has profiles for `python`, `dotnet-node`, and `rust`. For anything
else, use your own image, and your own steps if you need them.

## Use a different image

If the generated steps suit you and only the image is wrong:

```yaml
isolation:
  image: ghcr.io/acme/python-dev@sha256:...
```

Pin the image by digest. A tag can change without you knowing.

To try an image without editing the pipeline, set `FABRIEK_DEV_IMAGE`.

## What an image needs

| Requirement | Why |
| --- | --- |
| Linux | Windows containers are not supported |
| `/bin/sh` and `sleep` | Fabriek keeps the container running and runs commands in it |
| `/usr/bin/timeout` (coreutils) | Applies step timeouts |
| `python3` | Runs the network proxy for steps with `network: true` |
| Your toolchain | Compilers, package managers, and system libraries |

Commands run as **your user ID, not root**, with a read-only root filesystem and
`HOME=/tmp`. So:

- `apt-get install` does not work in a step. Install system packages when you
  build the image.
- Tools that write to their install folder fail. Point their cache at a folder in
  the workspace, using `env:` and [`caches:`](setup.md#4-caching).

## Write a profile

A profile describes an environment, so that `init` can use it in several repos:

```yaml
# my-go.yaml
name: my-go
engine_min: 2.0.0
description: Go project
isolation:
  image: ghcr.io/acme/go-dev:1.24
  cpus: 2
caches:
  - .go-build
gitignore_additions:
  - .go-build/
```

```bash
fabriek init --profile ./my-go.yaml --recipe ./go-steps.yaml
```

## Write a recipe

A recipe describes the steps. Write one when your install and test commands
differ from the bundled ones:

```yaml
# go-steps.yaml
name: go
placeholders:
  __MODULE_DIR__: .
steps:
  - name: prepare
    kind: command
    command: cd __MODULE_DIR__ && go mod download
    timeout: 3600
    network: true
    egress: { targets: [proxy.golang.org, sum.golang.org, storage.googleapis.com] }
    mounts: [{ path: ".", mode: rw }]
    rerun_on_resume: true
    on_pass: dev
  - name: dev
    kind: agent
    agent: dev
    mounts: [{ path: ".", mode: rw }]
    on_pass: test
  - name: test
    kind: command
    command: cd __MODULE_DIR__ && go test ./...
    mounts: [{ path: ".", mode: rw }]
    on_pass: commit
    on_fail: { goto: prepare, retry: true }
  - name: commit
    kind: action
    action: commit
    params: { message: "feat: {subject}" }
```

Placeholders look like `__NAME__`. `init` fills them in from what it finds in the
repo, asks you, or uses the default. Unlike `pipeline.yaml`, each step in a
recipe also needs a `kind:`.

After `init`, the result is an ordinary `pipeline.yaml` that you can edit.
