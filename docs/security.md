# Security model

Fabriek assumes that an agent may do something you did not intend, whether by
mistake or because of text it read. The design aims to limit what that can
reach.

## What a step can reach

By default, agent shells and command steps run in a Docker container:

| | Default | How to allow more |
| --- | --- | --- |
| **Files** | None | [`mounts:`](permissions.md#files), per step |
| **Network** | None | [`network:` and `egress:`](permissions.md#network), per step |
| **Secrets** | None | [`secrets:`](secrets.md), per step |
| **Git history** | None; the container has no `.git` | Not available |
| **Git commits** | Blocked | `isolation.allow_git_mutations` |
| **Docker socket** | Never mounted | Not available |

If Docker is not available, the run stops. It does not carry on without the
sandbox.

## What enforces it

The host kernel enforces the boundary, using the features Docker sets up:

| Kernel feature | Setting |
| --- | --- |
| Namespaces | `--network none`, or a per-run internal network for a networked step |
| Capabilities | `--cap-drop ALL` |
| Seccomp | Docker's default profile, or your own |
| Cgroups | Memory and CPU limits from `isolation:` |
| Filesystem | `--read-only` root, plus the folders you mount |
| User | Your own user ID, not root |

Setting `isolation.seccomp_profile` also adds back one capability,
`SYS_CHROOT`, which Chromium needs. The bundled `dotnet-node` profile sets it.

A networked step has no direct route out. Its traffic goes through a proxy that
allows only the hosts you list, and logs what it refuses.

Install and preparation commands are ordinary networked steps: they follow the
same proxy and `egress:` allowlist. See [Limitations](#limitations).

## What runs on your machine

Some parts run on the host, with your permissions:

- the engine, and the calls it makes to your LLM provider
- the `commit` action
- the live view and run history, served on `127.0.0.1` only
- extensions, custom tools, and backend plugins that you install

To keep agents from influencing those parts:

- **Fabriek must be installed outside the workspace.** A run refuses to start
  otherwise.
- **Extensions must live outside the workspace.** A module inside it is refused
  before it is imported.
- **The pipeline cannot change itself.** The pipeline file, agent prompts,
  `additional_files`, `aidlc-docs/`, and `tools/` must be unmodified when a run
  starts, and are left out of its commit.
- **Custom actions run in the sandbox,** like command steps.
- **Repository hooks are disabled** when the engine commits.

The commit is skipped if the worktree had uncommitted changes when the run
started.

## Other backends

The settings above describe the built-in Docker backend. You can plug in
another one, and it is then responsible for its own isolation. Fabriek does not
sandbox a plugin.

Fabriek includes a `local` backend that runs steps **directly on your machine,
with no sandbox**. It is there as an example and for testing. It is never used
unless you load its extension and select it. See
[Backend plugins](plugin-api.md).

## Limitations

- **Containers share the host kernel.** The sandbox is a hardened container,
  not a virtual machine. An exploit in the kernel or the container runtime
  could escape it. On macOS and Windows, that kernel belongs to Docker's Linux
  VM.
- **Install and preparation steps can leak code.** A command step that
  installs dependencies or builds the project runs with `network: true` under
  its `egress:` allowlist. If it builds your project, for example with
  `pip install -e .`, it can run code that an agent wrote on an earlier attempt.
- **Networked steps can leak code.** A step with `network: true` may run code an
  agent wrote, such as a test, and could send workspace data to any host you
  allowed. `egress: { class: browser }` allows every host.
- **Caches are shared.** Repositories that declare the same cache name share
  one writable folder.
- **Your LLM provider sees your code.** Requests include whatever the agent
  reads.
- **Tools other than `terminal` run on your machine.** This includes custom tools.
  The SDK's `file_editor` is also host-side; Fabriek rejects a prompt that lists
  it.
- **An agent sees the secrets you give it.** Output is scrubbed, but the agent
  has already read the value.
- **The commit depends on your routes.** The engine follows the pipeline as
  written. The generated pipelines commit when QA cannot verify a change. Set
  `on_unverifiable: failure` on the `qa` step to stop instead.

## Tightening a pipeline

1. Mount folders read-only unless the step must write to them.
2. Name exact hosts in `egress:` instead of using `class: browser`.
3. Keep downloads in command steps that name exact `egress:` targets instead
   of `class: browser`.
4. Give secrets to command steps, not agents.
5. Set `on_unverifiable: failure`.
6. Keep `deps_policy: locked`, so that an agent cannot add a dependency.

Every sandboxed command is recorded in `~/.fabriek/state/sandbox-audit.jsonl`.
