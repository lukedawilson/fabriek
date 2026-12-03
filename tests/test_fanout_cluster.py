"""Cluster dispatch for the fanout orchestrator (unit 6, step 9)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from fabriek.cluster.api import serve_api
from fabriek.cluster.auth import Identity, TokenMap
from fabriek.cluster.run_store import RunStore
from fabriek.cluster.submit import (build_submissions, pipeline_overrides,
                                     serialize_step)
from fabriek.engine.fanout import FanoutEntry, FanoutUsageError, _submit_cluster

WORKER = Identity("worker", "t", "", "worker")
TOKENS = TokenMap({WORKER.token: WORKER})


@pytest.fixture()
def api(tmp_path):
    store = RunStore(tmp_path / "runs.sqlite")
    httpd, _thread = serve_api(store, 0, token_map=TOKENS)
    yield store, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    store.close()


def _entries():
    return [FanoutEntry(slug="a", label="plan a", invocation=("--plan", "a")),
            FanoutEntry(slug="b", label="plan b", invocation=("--plan", "b"))]


def _args(base, **overrides):
    fields = dict(tenant="t", owner="o", api_url=base, api_token=WORKER.token,
                  repo_url="https://example.test/repo.git", base_ref="main",
                  git_author_name="Fabriek Test",
                  git_author_email="test@example.test",
                  git_token_ref=None, github_token_ref=None,
                  teams_webhook_ref=None)
    fields.update(overrides)
    return SimpleNamespace(**fields)


def _git(*argv, cwd=None):
    result = subprocess.run(["git", *argv], cwd=cwd, capture_output=True,
                            text=True, check=False)
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git("init", "--initial-branch=main", cwd=repo)
    _git("config", "user.name", "seed", cwd=repo)
    _git("config", "user.email", "seed@example.test", cwd=repo)
    (repo / "README.md").write_text("hello\n")
    _git("add", "-A", cwd=repo)
    _git("commit", "-m", "seed", cwd=repo)
    return repo


_GIT_SHA = "a" * 40


def test_build_submissions_one_run_per_entry():
    submissions = build_submissions(
        _entries(), pipeline=Path("pipeline.yaml"), repo_url="u",
        git_ref="main", git_sha=_GIT_SHA, tenant_id="t", owner_id="o",
        git_author_name="Fabriek Test", git_author_email="test@example.test",
        git_token_ref="git-token", github_token_ref="gh-token",
        teams_webhook_ref="teams-hook")
    assert [item.slug for item in submissions] == ["a", "b"]
    assert submissions[0].payload["tenant_id"] == "t"
    overrides = submissions[0].payload["overrides"]
    assert overrides["slug"] == "a"
    assert overrides["git_sha"] == _GIT_SHA
    assert overrides["git_author_name"] == "Fabriek Test"
    assert overrides["git_author_email"] == "test@example.test"
    assert overrides["git_token_ref"] == "git-token"
    assert overrides["github_token_ref"] == "gh-token"
    assert overrides["teams_webhook_ref"] == "teams-hook"


def test_build_submissions_requires_tenant_and_owner():
    common = dict(pipeline=Path("p"), repo_url="u", git_ref="main",
                  git_sha=_GIT_SHA, git_author_name="Fabriek Test",
                  git_author_email="test@example.test")
    with pytest.raises(ValueError, match="tenant"):
        build_submissions(_entries(), tenant_id="", owner_id="o", **common)
    with pytest.raises(ValueError, match="owner"):
        build_submissions(_entries(), tenant_id="t", owner_id="", **common)


def test_build_submissions_requires_a_resolved_sha_and_author():
    common = dict(pipeline=Path("p"), repo_url="u", git_ref="main",
                  tenant_id="t", owner_id="o")
    with pytest.raises(ValueError, match="sha"):
        build_submissions(_entries(), git_sha="", git_author_name="F",
                          git_author_email="f@example.test", **common)
    with pytest.raises(ValueError, match="author"):
        build_submissions(_entries(), git_sha=_GIT_SHA, git_author_name="",
                          git_author_email="", **common)

PIPELINE = """\
name: test-loop
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
max_attempts: 3
steps:
  - name: dev
    command: "true"
    on_pass: test
  - name: test
    command: "true"
    on_pass: success
    on_fail: { goto: dev, retry: true }
"""


def _pipeline(tmp_path):
    path = tmp_path / "pipeline.yaml"
    path.write_text(PIPELINE)
    return path


def test_submit_cluster_creates_one_run_per_entry(api, tmp_path, capsys):
    store, base = api
    code = _submit_cluster(_entries(), pipeline=_pipeline(tmp_path),
                           repo_root=_repo(tmp_path), args=_args(base))
    assert code == 0
    runs = store.list_runs(owner_id="o")
    assert len(runs) == 2
    assert {run.overrides["slug"] for run in runs} == {"a", "b"}
    assert "a: submitted" in capsys.readouterr().out


def test_submitted_runs_carry_the_pipeline_step_graph(api, tmp_path):
    store, base = api
    repo = _repo(tmp_path)
    _submit_cluster(_entries(), pipeline=_pipeline(tmp_path),
                    repo_root=repo, args=_args(base))
    sha = _git("rev-parse", "HEAD", cwd=repo)
    run = store.list_runs(owner_id="o")[0]
    names = [step["name"] for step in run.overrides["steps"]]
    assert names == ["dev", "test"]
    test_step = run.overrides["steps"][1]
    assert test_step["kind"] == "command"
    assert test_step["on_fail"] == "dev"
    assert test_step["retry"] is True
    assert run.overrides["max_attempts"] == 3
    assert run.overrides["git_sha"] == sha


def test_serialize_step_keeps_routing_and_verdicts():
    from fabriek.core.config import load_config
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "pipeline.yaml"
        path.write_text(PIPELINE)
        cfg = load_config(path)
    serialized = serialize_step(cfg.steps[1])
    assert serialized["argv"] == ["true"]
    assert serialized["on_pass"] == "success"
    assert serialized["on_fail"] == "dev"
    assert serialized["retry"] is True


def test_submit_cluster_requires_an_api_token(api):
    _, base = api
    with pytest.raises(FanoutUsageError, match="api-token"):
        _submit_cluster(_entries(), pipeline=Path("p"),
                        repo_root=Path.cwd(),
                        args=_args(base, api_token=None))


def test_submit_cluster_requires_api_url(api):
    _, base = api
    with pytest.raises(FanoutUsageError, match="api-url"):
        _submit_cluster(_entries(), pipeline=Path("p"),
                        repo_root=Path.cwd(), args=_args(base, api_url=None))


def test_fanout_parser_accepts_cluster_flags():
    from fabriek.engine.fanout import _fanout_parser
    args = _fanout_parser().parse_args(
        ["--cluster", "--tenant", "t", "--owner", "o",
         "--api-url", "http://api", "--api-token", "tok"])
    assert args.cluster is True
    assert args.tenant == "t"
    assert args.api_token == "tok"

MOUNT_PIPELINE = """\
name: mount-loop
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
steps:
  - name: dev
    command: "true"
    mounts: [{path: ".", mode: rw}]
    network: true
    egress: {targets: [example.test:443]}
    on_pass: success
"""


def test_serialize_step_carries_mounts_and_egress(tmp_path):
    from fabriek.core.config import load_config

    path = tmp_path / "pipeline.yaml"
    path.write_text(MOUNT_PIPELINE)
    cfg = load_config(path)
    serialized = serialize_step(cfg.steps[0])
    assert serialized["mounts"] == [{"path": ".", "mode": "rw"}]
    assert serialized["egress"] == {"class": "allowlist",
                                    "targets": ["example.test:443"]}



SERIALIZE_PIPELINE = """\
name: serialize-loop
agents_dir: sdk_agents
deps_policy: open
llm:
  model: openai/test
  base_url: https://example.test
  api_key_env: TEST_KEY
steps:
  - name: test
    command: "pytest tests && echo done"
    env: {FOO: bar, HOST_ONLY: null}
    timeout: 600
    on_pass: success
    on_unverifiable: success
"""


def test_serialize_step_carries_shell_timeout_env_and_unverifiable(tmp_path):
    from fabriek.core.config import load_config

    path = tmp_path / "pipeline.yaml"
    path.write_text(SERIALIZE_PIPELINE)
    cfg = load_config(path)
    serialized = serialize_step(cfg.steps[0])
    assert serialized["shell"] is True
    assert serialized["argv"] == []
    assert serialized["timeout"] == 600
    assert serialized["env"] == {"FOO": "bar"}
    assert serialized["on_unverifiable"] == "success"


def test_fanout_parser_accepts_git_identity_and_token_flags():
    from fabriek.engine.fanout import _fanout_parser

    args = _fanout_parser().parse_args([
        "--cluster", "--git-author-name", "A", "--git-author-email", "a@b",
        "--git-token-ref", "git", "--github-token-ref", "gh",
        "--teams-webhook-ref", "teams"])
    assert args.git_author_name == "A"
    assert args.git_author_email == "a@b"
    assert args.git_token_ref == "git"
    assert args.github_token_ref == "gh"
    assert args.teams_webhook_ref == "teams"


def test_build_submissions_carries_repo_relative_doc_paths(tmp_path):
    entries = [FanoutEntry(slug="a", label="plan a",
                           invocation=("--plan", "docs/a.md"))]
    submissions = build_submissions(
        entries, pipeline=Path("pipeline.yaml"), repo_url="u",
        git_ref="main", git_sha=_GIT_SHA, tenant_id="t", owner_id="o",
        git_author_name="Fabriek Test", git_author_email="test@example.test",
        repo_root=tmp_path)
    overrides = submissions[0].payload["overrides"]
    assert overrides["doc_paths"] == ["docs/a.md"]
    assert overrides["aidlc_unit"] is None


def test_build_submissions_re_roots_absolute_plan_paths(tmp_path):
    plan = tmp_path / "planning-docs" / "a.md"
    plan.parent.mkdir()
    plan.write_text("# a\n")
    entries = [FanoutEntry(slug="a", label="plan a",
                           invocation=("--plan", str(plan)))]
    submissions = build_submissions(
        entries, pipeline=Path("pipeline.yaml"), repo_url="u",
        git_ref="main", git_sha=_GIT_SHA, tenant_id="t", owner_id="o",
        git_author_name="Fabriek Test", git_author_email="test@example.test",
        repo_root=tmp_path)
    assert submissions[0].payload["overrides"]["doc_paths"] == [
        "planning-docs/a.md"]


def test_submit_cluster_resolves_head_to_the_checked_out_branch(api, tmp_path):
    store, base = api
    repo = _repo(tmp_path)
    _submit_cluster(_entries(), pipeline=_pipeline(tmp_path),
                    repo_root=repo, args=_args(base, base_ref="HEAD"))
    run = store.list_runs(owner_id="o")[0]
    assert run.git_ref == "main"


def test_cluster_dry_run_prints_submissions_and_posts_nothing(
        tmp_path, monkeypatch, capsys):
    import fabriek.cluster.submit as submit_mod

    def must_not_submit(*_args, **_kwargs):
        raise AssertionError("submit_all was called during a dry run")

    monkeypatch.setattr(submit_mod, "submit_all", must_not_submit)
    args = _args(None, api_url=None, api_token=None, dry_run=True)
    code = _submit_cluster(_entries(), pipeline=_pipeline(tmp_path),
                           repo_root=_repo(tmp_path), args=args)
    assert code == 0
    out = capsys.readouterr().out
    assert "a: pipeline=" in out
    assert "b: pipeline=" in out
    assert "repo_url=https://example.test/repo.git" in out
    assert "git_ref=main" in out
    assert "tenant=t" in out
    assert "owner=o" in out
    assert "submitted" not in out
