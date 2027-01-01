# Secrets

A secret's value never goes in `pipeline.yaml` or in the repo. The pipeline
says where to find it, and which steps get it.

```yaml
secrets:
  stripe:
    from: env
    key: STRIPE_TEST_KEY

steps:
  - name: integration
    command: pytest tests/integration -q
    mounts: [{ path: ., mode: rw }]
    secrets: [stripe]
    network: true
    egress: { targets: [api.stripe.com] }
```

The `integration` step sees the environment variable `STRIPE_TEST_KEY`. No
other step does.

## Where values come from

| `from:` | `key:` | Use it for |
| --- | --- | --- |
| `env` | An environment variable on your machine | Steps. The step gets it under the same name. |
| `file` | The path of a file on your machine. Add `json_key:` to read one field from a JSON file. | The `llm:` block. In a step, the variable would be named after the file path. |

If a value is missing, the run stops and names the secret and the steps that
need it.

To load variables from a file, keep it outside the repo:

```bash
fabriek fabriek/pipeline.yaml --plan plans/checkout.md --env ~/.config/myapp/fabriek.env
```

Variables that are already set take priority over the file.

## What fabriek does with them

- Reads them once, on the host, when the run starts.
- Passes each one only to the steps that list it, including command
  preparation steps when declared. Action steps cannot list them.
- Replaces the value in captured output, notes, reports, and saved state.

Scrubbing keeps secrets out of logs. It does not hide them from the step: an
agent that is given a secret can read it, and could send it to its LLM
provider. **Give secrets to command steps where you can**, and to an agent only
when its job needs one.

## No .env files

A run will not start if the root of the repo contains a `.env` file, or any
other `.env*` file, even one ignored by git. `.env.example`, `.env.template`,
and `.env.sample` are allowed.

To move an existing project over:

1. Move the values into your environment, or into a file outside the repo.
2. Add an entry under `secrets:` for each one.
3. List them on the steps that need them.
4. Change scripts that read `.env` to read environment variables.
5. Delete the `.env` file.
6. Check the pipeline with `--dry-run`, then do a real run.

## The LLM key

The key for your LLM is set in the `llm:` block, not here. It stays on the
host, and no step receives it. See [LLM providers](llm-providers.md).
