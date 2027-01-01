# pipeline.yaml reference

One file sets the steps, what each step can touch, and what happens when it
passes or fails. `fabriek init` writes a working one.

Unknown keys are errors, so a typing mistake stops the run instead of being
ignored. Relative paths start from the folder that holds the pipeline file,
except where noted.

## Example

```yaml
name: billing
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_env: OPENAI_API_KEY
  reasoning_effort: medium

agents_dir: sdk_agents
additional_files: [../AGENTS.md]
max_attempts: 20
deps_policy: locked
lockfiles: [uv.lock]

steps:
  - name: prepare
    command: uv sync --locked
    timeout: 3600
    network: true
    egress: { presets: [package-registries] }
    mounts: [{ path: ., mode: rw }]
    rerun_on_resume: true
    on_pass: dev

  - name: dev
    agent: dev
    mounts: [{ path: ., mode: rw }]
    produces: implementation-summary.md
    on_pass: test

  - name: test
    command: .venv/bin/pytest -q
    mounts: [{ path: ., mode: rw }]
    timeout: 900
    on_pass: review
    on_fail: { goto: prepare, retry: true }

  - name: review
    agent: review
    mounts: [{ path: ., mode: ro }]
    artifact: review-findings.md
    verdicts: { pass: APPROVED, fail: NEEDS CHANGES }
    on_pass: commit
    on_fail: { goto: prepare, retry: true }

  - name: commit
    action: commit
    params: { message: "feat: {subject}" }
```

## Top-level fields

### Required

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | text | The pipeline's name |
| `llm` | block | The default model. See [LLM fields](#llm-fields). |
| `agents_dir` | path | The folder of `<name>.agent.md` files |
| `steps` | list | The steps, in order. See [Step fields](#step-fields). |

### Optional

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `max_attempts` | number | `20` | Attempts for the whole run. |
| `additional_files` | list of paths | none | Files that every agent receives |
| `llms` | map | none | Other models that a step can choose by name |
| `deps_policy` | `locked`, `open` | `locked` | Whether agents may add dependencies. See [Dependency policy](#dependency-policy). |
| `lockfiles` | list of paths | none | Required when `deps_policy` is `locked` |
| `secrets` | map | none | Where to find secrets. See [Secrets](secrets.md). |
| `caches` | list of paths | none | Folders kept between runs. See [Caches and excluded files](#caches-and-excluded-files). |
| `sync_excludes` | list of patterns | none | Files that are never copied in or out |
| `companions` | map | none | Other repositories that steps can read. See [Files](permissions.md#reading-other-repositories). |
| `profile` | name or path | none | A toolchain profile: `python`, `dotnet-node`, `rust`, or a file |
| `isolation` | block | see below | Sandbox settings. See [Isolation](#isolation). |
| `extensions` | list | none | Extensions to load, as `module:Class` |
| `extensions_dir` | path | `~/.fabriek/extensions` | Where extensions are found. Must be outside the repo. |
| `backend` | name | `docker` | The backend that runs the steps. See [Backend plugins](plugin-api.md). |
| `backend_config` | map | none | Settings passed to that backend |
| `state_dir` | path | `~/.fabriek/runs/<hash>` | Where progress is saved |
| `env_allowlist` | list | none | Host variables for processes fabriek starts outside the sandbox. They never reach a step. |

## Step fields

### Choose one kind

Every step has a `name` and exactly one of these:

| Field | Kind | Passes when |
| --- | --- | --- |
| `agent: <name>` | An LLM agent | It finishes, or gives a passing verdict if `verdicts:` is set |
| `command: <shell>` | A shell command | It exits with code 0 |
| `action: <name>` | `commit`, or [your own action](extensions.md#custom-actions) | It succeeds |
| `brief_inputs: {...}` | An agent that condenses documents for later agents | It finishes |

### Routes

| Field | If you leave it out |
| --- | --- |
| `on_pass` | Go to the next step, or finish after the last one |
| `on_fail` | The run fails |
| `on_unverifiable` | **Treated as a pass** |
| `on_env` | The run stops, and the agent's report is saved |

A route is a step name, `success`, `failure`, or a retry:

```yaml
on_fail: { goto: dev, retry: true }
```

`retry: true` uses one attempt and gives the failing output to the agent. When
no attempts are left, the run fails. Fabriek never loops unless you write a
route that does.

A failed command step with no `on_fail` ends the run at once. Its step verdict
is `fail`, and the run records a terminal failure outcome but sets no
hard-failure marker and writes no `last-error.md`, so `--resume` does not
re-enter it. A failed `prepare` or `qa-prepare` command therefore needs a
fresh run.

### Access

These work on agent, command, and custom action steps. The `commit` action
accepts none of them.

| Field | Default | Meaning |
| --- | --- | --- |
| `mounts` | no files | Folders the step can see. See [Files](permissions.md#files). |
| `network` | `false` | Allow network access through the proxy |
| `egress` | no hosts | Which hosts. See [Network](permissions.md#network). |
| `companions` | none | Other repositories to mount read-only |
| `secrets` | none | Secrets the step receives. Agent and command steps only. |

### Agent steps

| Field | Default | Meaning |
| --- | --- | --- |
| `produces` | none | Save the agent's final answer under this name |
| `artifact` + `verdicts` | none | Save the final answer, and require a verdict. Use both or neither, and not with `produces`. |
| `verdict_retries` | `2` | Extra tries when the agent does not give a valid verdict |
| `llm` | the `llm:` block | Use a model from `llms:` |
| `reasoning_effort` | from the model | `low`, `medium`, `high`, `xhigh`, or `none` |
| `custom_prompt` | none | Extra instructions: text, or a file path |
| `max_iterations` | `500` | Most turns the agent may take |
| `finalize_nudge_turns` | none | Remind the agent to finish when this many turns are left. Needs `max_iterations`. |
| `terminal_timeout` | `600` | Seconds allowed for one terminal command |
| `forbidden_commands` | git changes, docker | More patterns to refuse. See [Agent prompts](agent-prompts.md#commands-an-agent-may-not-run). |

`verdicts:` maps each outcome to the word the agent must use:

```yaml
verdicts: { pass: PASS, fail: FAIL, unverifiable: UNVERIFIABLE, env: ENV }
```

`pass` and `fail` are required. `unverifiable` means the agent could not check.
`env` means that something outside the code is broken, such as a service that is
down. The verdict comes from the `record_verdict` tool, never from the agent's
prose.

### Command steps

| Field | Default | Meaning |
| --- | --- | --- |
| `timeout` | `600` | Seconds before the command is stopped |
| `rerun_on_resume` | `false` | Run this again when a run is resumed, to rebuild output that is not in git |

Dependency installation and build preparation are ordinary command steps:
declare `network: true` and an `egress:` allowlist, then route to the next step
with `on_pass`. There is no separate pre-step hook.

### Environment

For agent and command steps:

| Field | Meaning |
| --- | --- |
| `env` | Variables for the step |

```yaml
env:
  LOG_LEVEL: debug
  CI: null                              # copy the value from your machine
  CARGO_HOME: "{export}/.cargo-cache"   # {export} is the repo's path in the container
```

A step gets only `PATH`, `HOME`, `LANG`, `LC_ALL`, `TERM`, the variables you list,
and its secrets. Nothing else is copied from your machine.

### Brief steps

A brief step reads long documents once and writes a short version for the agents
after it. It runs again only if its inputs change.

```yaml
- name: brief
  brief_inputs:
    include: [AGENTS.md, "docs/adr/*.md"]
    env_facts: ["There is no .git folder. Use find and ls."]
  on_pass: dev
```

| Key | Meaning |
| --- | --- |
| `include` | Files to condense, relative to the repo root. Wildcards work. |
| `env_facts` | Facts to pass on word for word |
| `sections` | The headings to write. The default is Repo rules digest, Unit scope digest, Environment facts, Open risks. |

### Action steps

`params:` passes values to the action. `commit` needs `message`, and
`{subject}` in it becomes the plan's name.

## LLM fields

For `llm:`, and for each entry under `llms:`:

| Field | Meaning |
| --- | --- |
| `model` | Required. The model name, with a provider prefix where one is needed. |
| `base_url` | The API address |
| `api_key_env` | The environment variable that holds the key |
| `api_key_secret` | Or the file that holds it: `from`, `key`, `json_key` |
| `headers` | Extra HTTP headers |
| `reasoning_effort` | The default for steps that use this model |
| `timeout` | Seconds to wait for a response. Not limited by default. |

Set exactly one of `api_key_env` and `api_key_secret`. See
[LLM providers](llm-providers.md) for examples.

An entry in `llms:` replaces the whole block, not just the fields you set. You
cannot name one `default`.

### Reasoning effort

Reasoning is off unless you set an effort. A model that always reasons, such as
`deepseek-flash`, needs one, and the run stops with an explanation if it is
missing.

A sensible start is `medium` for briefs and qa, `high` for dev, and `xhigh` for
review, because review is the last look before the commit.

## Isolation

| Field | Default | Meaning |
| --- | --- | --- |
| `image` | from the profile | The container image. Pin it by digest. |
| `memory` | `4g` | Memory limit |
| `cpus` | `2` | CPU limit |
| `allow_git_mutations` | `false` | Allow git commands that change history |
| `seccomp_profile` | Docker's | A profile file, or `bundled:chromium-userns` for [a browser](browser-sandbox.md) |
| `state_dir` | `~/.fabriek/state` | Where caches and the audit log are kept |

These settings change the Docker sandbox. None of them turns it off.

## Caches and excluded files

```yaml
caches: [.nuget-packages, qa/node_modules]
sync_excludes: ["**/bin/**", "**/obj/**", qa/.artifacts]
```

**`caches:`** are folders kept on your machine and shared by every run, and by
every repository that uses the same name. They are never copied back into the
repo. A step cannot mount a cache folder, or a folder inside one, in `mounts:`.

**`sync_excludes:`** are hidden from steps and never copied back. In a pattern,
`*` also matches `/`, so `*.dll` matches at any depth.

Use a cache for downloads you want to keep, and an exclude for build output you
do not.

## Dependency policy

`deps_policy:` controls whether an agent may add dependencies.

| Value | What happens |
| --- | --- |
| `locked` | The agent may not add any. If it needs one, it says so, and the run stops for you to update the lockfile. |
| `open` | The agent may add exact versions to the manifest. A networked step installs them. |

With `locked`, use an install command that refuses to change the lockfile:

| Toolchain | Command | Lockfile |
| --- | --- | --- |
| Python | `uv sync --locked` | `uv.lock` |
| Node | `npm ci` | `package-lock.json` |
| .NET | `dotnet restore --locked-mode` | `packages.lock.json` |

The generated `restore` step also checks for known vulnerabilities. In the
`python` profile, it reports the ones you already had, and fails only on new
ones.

## Files left out of the commit

The pipeline file, `agents_dir`, `additional_files`, `aidlc-docs/`, and `tools/`
are never committed by a run, so an agent cannot change its own rules. They must
have no uncommitted changes when a run starts.

If a repo contains an `engine-allowlist.yaml` for its current AI-DLC unit, a step
that changes a file outside that list fails.
