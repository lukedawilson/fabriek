"""Storage split: single-writer store, shared run data (unit 6, ID-4)."""

from __future__ import annotations

from fabriek.cluster.deploy import load_manifests

ENGINE_IMAGE = "fabriek-engine:test"


def _documents(**kwargs):
    kwargs.setdefault("run_data_storage_class", "local-path")
    kwargs.setdefault("run_data_access_mode", "ReadWriteMany")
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


def test_run_data_claim_honours_the_explicit_access_mode():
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


def test_missing_storage_class_fails_before_apply():
    import pytest

    from fabriek.cluster.deploy import ManifestError

    with pytest.raises(ManifestError, match="--run-data-storage-class"):
        load_manifests(engine_image=ENGINE_IMAGE,
                       run_data_access_mode="ReadWriteOnce")


def test_missing_access_mode_fails_before_apply():
    import pytest

    from fabriek.cluster.deploy import ManifestError

    with pytest.raises(ManifestError, match="--run-data-access-mode"):
        load_manifests(engine_image=ENGINE_IMAGE,
                       run_data_storage_class="local-path")


def test_kind_values_render_local_path_and_read_write_once():
    docs = _documents(run_data_storage_class="local-path",
                      run_data_access_mode="ReadWriteOnce")
    claim = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-data")]
    assert claim["spec"]["storageClassName"] == "local-path"
    assert claim["spec"]["accessModes"] == ["ReadWriteOnce"]


def test_explicit_rwx_class_renders_unchanged():
    docs = _documents(run_data_storage_class="azurefile-csi",
                      run_data_access_mode="ReadWriteMany")
    claim = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-data")]
    assert claim["spec"]["storageClassName"] == "azurefile-csi"
    assert claim["spec"]["accessModes"] == ["ReadWriteMany"]


def _existing(*, storage_class, modes, size="20Gi"):
    from types import SimpleNamespace

    return SimpleNamespace(spec=SimpleNamespace(
        storage_class_name=storage_class, access_modes=list(modes),
        resources=SimpleNamespace(requests={"storage": size})))


def _claim_doc(**overrides):
    spec = {"storageClassName": "local-path", "accessModes": ["ReadWriteOnce"],
            "resources": {"requests": {"storage": "20Gi"}}}
    spec.update(overrides)
    return {"kind": "PersistentVolumeClaim",
            "metadata": {"name": "fabriek-run-data"}, "spec": spec}


def test_apply_refuses_a_class_mismatch_with_the_backup_instruction():
    import pytest

    from fabriek.cluster.deploy import ManifestError, _assert_pvc_size

    with pytest.raises(ManifestError, match="backup"):
        _assert_pvc_size(_existing(storage_class=None,
                                   modes=["ReadWriteOnce"]),
                         _claim_doc())


def test_apply_refuses_an_access_mode_mismatch():
    import pytest

    from fabriek.cluster.deploy import ManifestError, _assert_pvc_size

    with pytest.raises(ManifestError, match="access modes are immutable"):
        _assert_pvc_size(_existing(storage_class="local-path",
                                   modes=["ReadWriteMany"]),
                         _claim_doc())


def test_storage_substitution_leaves_the_store_claim_untouched():
    docs = _documents(run_data_storage_class="local-path",
                      run_data_access_mode="ReadWriteOnce")
    store = _by_identity(docs)[("PersistentVolumeClaim", "fabriek-run-store")]
    assert store["spec"]["accessModes"] == ["ReadWriteOnce"]
    assert "storageClassName" not in store["spec"]
    assert store["spec"]["resources"]["requests"]["storage"] == "5Gi"


def test_migration_refusal_is_scoped_to_the_named_claim():
    from fabriek.cluster.deploy import _assert_pvc_size

    unrelated = _claim_doc()
    unrelated["metadata"] = {"name": "fabriek-run-store"}
    unrelated["spec"] = {"accessModes": ["ReadWriteOnce"],
                         "resources": {"requests": {"storage": "5Gi"}}}
    # A matching, unrelated claim passes the immutable-field check; the
    # backup/recreate instruction never fires for a claim that is not the
    # run-data claim under migration.
    _assert_pvc_size(_existing(storage_class=None,
                               modes=["ReadWriteOnce"], size="5Gi"),
                     unrelated)


def test_apply_accepts_a_matching_claim():
    from fabriek.cluster.deploy import _assert_pvc_size

    _assert_pvc_size(_existing(storage_class="local-path",
                               modes=["ReadWriteOnce"]), _claim_doc())
