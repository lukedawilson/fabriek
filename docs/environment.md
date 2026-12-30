# Environment and files

## Environment variables

| Variable | Effect |
| --- | --- |
| The name in `api_key_env:` | Your LLM key, for example `OPENAI_API_KEY` |
| `FABRIEK_DEV_IMAGE` | Use this image for every run, whatever the pipeline says |
| `FABRIEK_RUNS_ROOT` | Where `report` and `run-status` look for runs. Default: `~/.fabriek/runs`. |
| `FABRIEK_STATE_DIR` | Where `report` looks for the sandbox audit log |
| `FABRIEK_TRACEBACK` | Set to `1` to print full Python tracebacks |
| `FABRIEK_COPILOT_CLIENT_ID` | The OAuth client ID used by `copilot-login` |
| `FABRIEK_CLAUDE_CLIENT_ID` | The OAuth client ID used by `claude-login` |

Variables that start with `FABRIEK_FANOUT_` are used between fabriek's own
processes. Do not set them.

To load variables from a file outside the repo, use `--env FILE`.

## Where things are stored

Nothing is stored in your repo except the pipeline and prompts.

| Path | Contents |
| --- | --- |
| `~/.fabriek/runs/<pipeline-hash>/` | Saved progress, step outputs, and `last-error.md` |
| `~/.fabriek/state/caches/` | Package caches declared with `caches:` |
| `~/.fabriek/state/sandbox-audit.jsonl` | A record of every sandboxed command |
| `~/.fabriek/state/container-registry.jsonl` | The containers fabriek has started |
| `~/.fabriek/auth/` | Copilot and Claude login tokens |
| `~/.fabriek/extensions/` | Your extensions |
| `../fanout-<name>` | The worktree for a run, beside your repo |

Two settings move them, and they are easy to confuse:

- `state_dir:` at the top level moves the saved progress for that pipeline.
- `isolation.state_dir:` moves the caches, audit log, and container records.

## Freeing space

- **Worktrees:** `git worktree list`, then `git worktree remove <path>`.
- **Caches:** delete the folder under `~/.fabriek/state/caches/`.
- **Containers left by a crash:** `fabriek containers` lists them, and
  `fabriek containers --reap` removes the ones whose run has ended.
- **Old runs:** delete their folder under `~/.fabriek/runs/`. They disappear from
  the history and can no longer be resumed.
