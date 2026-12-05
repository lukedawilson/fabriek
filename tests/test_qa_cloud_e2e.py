"""Unit and dry-run coverage for the L2 cloud e2e driver.

The live run needs AKS, ACR, a real LLM key, and private GitHub repos, so these
tests keep the same split as qa-e2e: pure artifact generation and the local
workspace builder run here; the cloud stages are exercised by the script when
the operator supplies the environment.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import pytest

import qa_cloud_e2e as cloud


def test_pipeline_uses_one_real_agent_stage_and_a_command_verifier():
    pipeline = cloud.render_pipeline()
    assert "agent: llm_smoke" in pipeline
    assert "api_key_secret" in pipeline
    assert "tenant/OPENAI_API_KEY" in pipeline
    assert "name: verify" in pipeline
    assert "llm-result.txt" in pipeline
    assert "max_attempts: 1" in pipeline
    assert "cpus: 0.5" in pipeline


def test_repo_tree_is_committed_with_tracked_pipeline_and_agent(tmp_path):
    repo = tmp_path / "alpha"
    sha = cloud.write_repo_tree(
        repo, marker="alpha", repo_name="fabriek-cloud-e2e-alpha")

    assert len(sha) == 40
    tracked = subprocess.run(
        ["git", "-C", str(repo), "ls-files"],
        check=True, capture_output=True, text=True,
    ).stdout.splitlines()
    assert "fabriek/pipeline.yaml" in tracked
    assert "agents/llm_smoke.agent.md" in tracked
    assert "planning-docs/demo.md" in tracked


def test_apply_command_carries_image_storage_tenant_and_profile():
    command = cloud.build_apply_command(
        engine_image="registry.example/fabriek@sha256:" + "a" * 64,
        storage_class="azurefile-csi",
        access_mode="ReadWriteMany",
        tenant="cloud-e2e",
        tenant_secret="tenant-cloud-e2e",
        profile_file=Path("fabriek/egress-profiles.yaml"),
    )
    joined = " ".join(command)
    assert "cluster apply" in joined
    assert "registry.example/fabriek@sha256:" in joined
    assert "--run-data-storage-class azurefile-csi" in joined
    assert "--run-data-access-mode ReadWriteMany" in joined
    assert "--tenant-secret cloud-e2e=tenant-cloud-e2e" in joined
    assert "--egress-profile-file fabriek/egress-profiles.yaml" in joined


def test_submit_command_is_cluster_version_two_with_git_credential():
    command = cloud.build_submit_command(
        api_url="http://127.0.0.1:18080",
        repo_url="https://github.com/lukedawilson/fabriek-cloud-e2e-alpha.git",
        repo_root=Path("/tmp/alpha"),
        tenant="cloud-e2e",
        owner="lukedawilson",
        git_token_ref="tenant/GIT_PAT",
    )
    joined = " ".join(command)
    assert "--cluster" in joined
    assert "--api-url http://127.0.0.1:18080" in joined
    assert "--tenant cloud-e2e" in joined
    assert "--owner lukedawilson" in joined
    assert "--git-token-ref tenant/GIT_PAT" in joined
    assert "--repo-url https://github.com/lukedawilson/fabriek-cloud-e2e-alpha.git" in joined
    assert "--api-token" not in joined


def test_token_maps_contain_worker_viewer_and_retention_identities():
    tokens = cloud.TokenMaterial.create("cloud-e2e", "lukedawilson")
    viewer = cloud.decode_token_map(tokens.viewer_map)
    system = cloud.decode_token_map(tokens.system_map)
    assert viewer[tokens.viewer_token]["role"] == "viewer"
    assert viewer[tokens.viewer_token]["owner_id"] == "lukedawilson"
    assert system[tokens.worker_token]["role"] == "worker"
    assert system[tokens.retention_token]["role"] == "retention"


def test_dry_run_builds_two_repos_and_prints_the_cloud_plan(tmp_path, capsys):
    rc = cloud.main(["--dry-run", "--workdir", str(tmp_path)])

    assert rc == 0
    out = capsys.readouterr().out
    assert "fabriek-cloud-e2e-alpha" in out
    assert "fabriek-cloud-e2e-beta" in out
    assert (tmp_path / "alpha" / "fabriek" / "pipeline.yaml").is_file()
    assert (tmp_path / "beta" / "fabriek" / "pipeline.yaml").is_file()
    assert "agent: llm_smoke" in (
        tmp_path / "alpha" / "fabriek" / "pipeline.yaml").read_text()


def test_dry_run_does_not_require_cloud_credentials(tmp_path, monkeypatch,
                                                     capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_PERSONAL_ACCESS_TOKEN", raising=False)

    assert cloud.main(["--dry-run", "--workdir", str(tmp_path)]) == 0
    assert "dry-run" in capsys.readouterr().out.lower()


def test_preflight_requires_key_and_git_token(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GITHUB_PERSONAL_ACCESS_TOKEN", raising=False)
    with pytest.raises(cloud.CloudE2EError, match="OPENAI_API_KEY"):
        cloud._preflight(argparse.Namespace(
            engine_image=None, no_build=False))
