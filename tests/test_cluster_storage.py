"""Storage split: single-writer store, shared run data (unit 6, ID-4)."""

from __future__ import annotations

from fabriek.cluster.deploy import load_manifests

ENGINE_IMAGE = "fabriek-engine:test"


def _documents(**kwargs):
    return load_manifests(engine_image=ENGINE_IMAGE, **kwargs)


def _by_identity(documents):
    return {(doc.get("kind"), doc.get("metadata", {}).get("name")): doc
            for doc in documents}


def _pod_spec(doc):
    if doc["kind"] == "CronJob":
        return doc["spec"]["jobTemplate"]["spec"]["template"]["spec"]
    return doc["spec"]["template"]["spec"]


def _mounts(documents):
    """(workload name, mount name, readOnly) for every control-plane pod."""
    for doc in documents:
        if doc.get("kind") not in {"Deployment", "CronJob"}:
            continue
        name = doc["metadata"]["name"]
        for container in _pod_spec(doc)["containers"]:
            for mount in container.get("volumeMounts", []):
                yield name, mount["name"], bool(mount.get("readOnly"))


def test_store_claim_is_read_write_once():
    docs = _documents()
    store = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-store")]
    assert store["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert store["spec"]["resources"]["requests"]["storage"] == "5Gi"


def test_only_the_api_mounts_the_store():
    docs = _documents()
    mounting = {workload for workload, name, _ in _mounts(docs)
                if name == "run-store"}
    assert mounting == {"fabriek-submission-api"}


def test_api_does_not_mount_run_data():
    docs = _documents()
    mounting = {workload for workload, name, _ in _mounts(docs)
                if name == "run-data"}
    assert "fabriek-submission-api" not in mounting


def test_run_data_claim_defaults_to_read_write_many():
    docs = _documents()
    claim = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-data")]
    assert claim["spec"]["accessModes"] == ["ReadWriteMany"]


def test_run_data_roles_split_write_and_read_only_mounts():
    docs = _documents()
    mounts = {(workload, read_only) for workload, name, read_only in _mounts(docs)
              if name == "run-data"}
    assert ("fabriek-workers", False) in mounts
    assert ("fabriek-retention", False) in mounts
    assert ("fabriek-viz", True) in mounts


def test_kind_override_makes_run_data_single_node_read_write_once():
    docs = _documents(run_data_access_mode="ReadWriteOnce")
    claim = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-data")]
    assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]
