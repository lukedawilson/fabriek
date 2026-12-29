# Development environment

```bash
git clone git@github.com:lukedawilson/fabriek.git
cd fabriek
pipx install --pip-args="--pre" fabriek # engine venv OUTSIDE the workspace (self-check)
export OPENAI_API_KEY=...                     # set your LLM key in the host env (no .env in the repo)
python -m pytest tests/ -q                    # full suite; Docker tests make real LLM calls
python -m pytest tests/ -q -m "not docker"    # fast suite (in-repo .venv is for tests only)
fabriek fabriek/pipeline.yaml --dry-run   # run the shipped pipeline
.venv-sandbox/bin/python tests/smoke/viz_demo.py  # viz demo - scripted replay, no pipeline needed
.venv-sandbox/bin/python tests/smoke/viz_demo.py --fanout  # history + stats pages over fixture runs
```

- `setup-venv.sh` builds the throwaway `.venv` for local `pytest` runs. The
  loop itself must run from the pipx install - never an in-workspace `.venv`,
  which the startup self-check refuses.
- Docker-marked integration tests need a local daemon; CI runs them on Linux.
- The shipped pipeline (`fabriek/pipeline.yaml`) dogfoods the tool
  on its own repo - dev -> test -> review -> qa -> commit, with the engine's own
  three agent definitions in `sdk_agents/`.
- CI: `ci.yml` (unit + integration suite, ubuntu), `publish-image.yml`
  (multi-arch dev image, amd64 + arm64), `release.yml` (PyPI publishing and
  the version-matched worker image).
- Pre-publish tooling can point `FABRIEK_DEV_IMAGE` at a locally
  built dev image.

## Real end-to-end run

`./qa-e2e.sh` runs the real fanout against generated repositories. It needs a
running Docker daemon and a non-empty `OPENAI_API_KEY` for the DeepSeek
endpoint. The default mode builds two sibling repositories and a fanout
manifest; `--in-repo` builds one repository with two plan documents.

Each entry runs a write stage and a verify stage. `QA_E2E_SECONDS` is the total
duration per entry and is split evenly across both stages, which sleep so the
live pages have time to update. The parent serves a live fanout page and a flat
history for the whole fanout; Ctrl+c stops it.

`--dry-run` builds the workspace and prints the plans without Docker, the API
key, or any run. The `tests/test_qa_e2e.py` dry-run tests load each generated
pipeline and validate the generated agent files directly, because the fanout
dry-run path only renders plans. The real tests are marked `docker`, but the
marker only excludes them when the run passes `-m "not docker"`, so they make
billable LLM requests when Docker and the key are available. `--keep`
preserves the workspace and worktrees; the script clears any inherited
`FABRIEK_RUNS_ROOT` so history discovery uses the default runs root.

## Branching and merges

`origin/main` is protected. Every change lands through a pull request;
direct pushes and direct merges to `origin/main` are blocked. Let CI pass
and get the pull request reviewed before merging.

## Building the documentation site

The manual lives in `docs/` and is built with MkDocs Material:

```bash
pip install ".[docs]"
mkdocs serve    # live preview
mkdocs build --strict
```

The site deploys to GitHub Pages from `.github/workflows/docs.yml` on every
push that touches `docs/` or `mkdocs.yml`, after every release, and once a
day. Each deploy also publishes `assets/repo-badge-on-dark.svg` and
`assets/repo-badge-on-light.svg`, which show the latest release, stars, and
forks (`tools/build_repo_badge.py`). Internal docs (`docs/specs/`,
`docs/incidents/`, and the standalone analyses) are excluded from the site
nav via `exclude_docs:` in `mkdocs.yml`.
