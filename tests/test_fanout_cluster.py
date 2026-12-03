"""Cluster dispatch for the fanout orchestrator (unit 6, step 9)."""

from __future__ import annotations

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
    fields = dict(tenant="t", owner="o", api_url=base,
                  api_token=WORKER.token,
                  repo_url="https://example.test/repo.git", base_ref="main")
    fields.update(overrides)
    return SimpleNamespace(**fields)


def test_build_submissions_one_run_per_entry():
    submissions = build_submissions(
        _entries(), pipeline=Path("pipeline.yaml"), repo_url="u",
        git_ref="main", tenant_id="t", owner_id="o")
    assert [item.slug for item in submissions] == ["a", "b"]
    assert submissions[0].payload["tenant_id"] == "t"
    assert submissions[0].payload["overrides"]["slug"] == "a"


def test_build_submissions_omits_identity_when_unset():
    submissions = build_submissions(_entries(), pipeline=Path("p"),
                                    repo_url="u", git_ref="main")
    assert "tenant_id" not in submissions[0].payload
    assert "owner_id" not in submissions[0].payload


def test_build_submissions_includes_explicit_identity():
    submissions = build_submissions(_entries(), pipeline=Path("p"),
                                    repo_url="u", git_ref="main",
                                    tenant_id="t", owner_id="o")
    assert submissions[0].payload["tenant_id"] == "t"
    assert submissions[0].payload["owner_id"] == "o"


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
                           repo_root=Path.cwd(), args=_args(base))
    assert code == 0
    runs = store.list_runs(owner_id="o")
    assert len(runs) == 2
    assert {run.overrides["slug"] for run in runs} == {"a", "b"}
    assert "a: submitted" in capsys.readouterr().out


def test_submitted_runs_carry_the_pipeline_step_graph(api, tmp_path):
    store, base = api
    _submit_cluster(_entries(), pipeline=_pipeline(tmp_path),
                    repo_root=Path.cwd(), args=_args(base))
    run = store.list_runs(owner_id="o")[0]
    names = [step["name"] for step in run.overrides["steps"]]
    assert names == ["dev", "test"]
    test_step = run.overrides["steps"][1]
    assert test_step["kind"] == "command"
    assert test_step["on_fail"] == "dev"
    assert test_step["retry"] is True
    assert run.overrides["max_attempts"] == 3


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

