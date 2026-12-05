"""Engine image hygiene: dockerignore, pinned base, non-root, fsGroup."""

from __future__ import annotations

from pathlib import Path

from fabriek.cluster.deploy import load_manifests

ROOT = Path(__file__).resolve().parents[1]
BASE_DIGEST = ("python:3.12-slim@sha256:"
               "5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016")
CONTROL_PLANE = {
    ("Deployment", "fabriek-submission-api"),
    ("Deployment", "fabriek-workers"),
    ("Deployment", "fabriek-viz"),
    ("CronJob", "fabriek-retention"),
}


def test_dockerignore_excludes_env_files():
    patterns = set((ROOT / ".dockerignore").read_text().split())
    for pattern in (".env", ".env.*", "**/.env", "**/.env.*", "*.env",
                    ".envrc"):
        assert pattern in patterns, pattern


def test_engine_dockerfile_pins_the_base_and_runs_non_root():
    text = (ROOT / "Dockerfile.engine").read_text(encoding="utf-8")
    assert f"FROM {BASE_DIGEST}" in text
    # No floating base tag anywhere.
    assert "FROM python:3.12-slim\n" not in text
    assert "USER 1000" in text
    assert "HOME=/home/fabriek" in text
    assert "chown -R 1000:1000 /src /workspace" in text
    assert "[cloud]" in text


def test_all_control_plane_manifests_set_fsgroup_1000():
    documents = load_manifests(
        engine_image="fabriek-engine:test",
        run_data_storage_class="local-path",
        run_data_access_mode="ReadWriteOnce")
    seen = set()
    for document in documents:
        key = (document.get("kind"),
               document.get("metadata", {}).get("name"))
        if key not in CONTROL_PLANE:
            continue
        spec = document["spec"]
        if key[0] == "CronJob":
            spec = spec["jobTemplate"]["spec"]
        pod = spec["template"]["spec"]
        assert pod["securityContext"]["fsGroup"] == 1000, key
        seen.add(key)
    assert seen == CONTROL_PLANE
