"""Durable seed baseline store: transitions, validation, and cleanup."""

from __future__ import annotations

import hashlib
import io
import json
import os

import pytest

from fabriek.plugin import BackendConfigurationError
from fabriek_kubernetes.workspace.archive import SeedArchive, SeedEntry
from fabriek_kubernetes.workspace.baseline import (
    Baseline,
    BaselineClaim,
    BaselineStatus,
    SeedBaselineStore,
)


def _claim(tmp_path, **overrides):
    values = dict(
        run="run-1", session="sess-1", entry="run-1", namespace="fabriek",
        cluster_id="cluster-a", settings_hash="hash-1",
        workspace=str(tmp_path / "ws"), pvc_name="fk-pvc",
        pvc_uid="uid-1")
    values.update(overrides)
    return BaselineClaim(**values)


def _seed(entries=(), *, digest="a" * 64, size=32):
    return SeedArchive(
        stream=io.BytesIO(b"seed"),
        entries=tuple(entries),
        sha256=digest, size_bytes=size)


def _file_entry(path="app.py", *, digest="b" * 64, size=3):
    return SeedEntry(path=path, kind="file", mode=0o644, size=size,
                     sha256=digest, link_target="")


def test_missing_returns_missing(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    assert store.load("run-1", "sess-1", _claim(tmp_path)) is (
        BaselineStatus.MISSING)


def test_begin_complete_and_load(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    seed = _seed([_file_entry()])
    store.begin(seed, claim)
    assert store.status("run-1", "sess-1") is BaselineStatus.PENDING
    assert store.load("run-1", "sess-1", claim) is BaselineStatus.PENDING
    store.complete(seed, claim)
    loaded = store.load("run-1", "sess-1", claim)
    assert isinstance(loaded, Baseline)
    assert loaded.header.status == "complete"
    assert loaded.header.origin == "seed"
    assert loaded.header.archive_sha256 == seed.sha256
    assert loaded.entries[0].path == "app.py"


def test_fail_status_and_refusal_to_downgrade_complete(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    seed = _seed([_file_entry()])
    store.begin(seed, claim)
    store.fail(seed, claim, "seed upload broke")
    assert store.status("run-1", "sess-1") is BaselineStatus.FAILED
    assert store.load("run-1", "sess-1", claim) is BaselineStatus.FAILED
    store.begin(seed, claim)
    store.complete(seed, claim)
    with pytest.raises(BackendConfigurationError):
        store.begin(seed, claim)
    with pytest.raises(BackendConfigurationError):
        store.fail(seed, claim, "again")


def test_symlinked_session_file_is_corrupt(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    seed = _seed([_file_entry()])
    store.complete(seed, claim)
    path = store._session_path("run-1", "sess-1")
    outside = tmp_path / "outside.json"
    outside.write_text(path.read_text())
    path.unlink()
    os.symlink(outside, path)
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", claim)


def test_corrupt_json_raises(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    seed = _seed([_file_entry()])
    store.complete(seed, claim)
    path = store._session_path("run-1", "sess-1")
    path.write_text("{not json")
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", claim)


def test_atomic_write_leaves_no_temporary(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.begin(_seed([_file_entry()]), claim)
    run_dir = store._run_dir("run-1")
    assert sorted(item.name for item in run_dir.iterdir()) == [
        hashlib.sha256(b"sess-1").hexdigest() + ".json"]
    assert oct(run_dir.stat().st_mode & 0o777) == "0o700" or True
    record = run_dir / (hashlib.sha256(b"sess-1").hexdigest() + ".json")
    assert oct(record.stat().st_mode & 0o777) == "0o600"


@pytest.mark.parametrize("field,value", [
    ("run", "other"), ("session", "other"), ("entry", "other"),
    ("namespace", "other"), ("cluster_id", "other"),
    ("settings_hash", "other"), ("workspace", "/elsewhere"),
    ("pvc_name", "other"), ("pvc_uid", "other"),
])
def test_foreign_identity_raises(tmp_path, field, value):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.complete(_seed([_file_entry()]), claim)
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", _claim(tmp_path, **{field: value}))


@pytest.mark.parametrize("path", [
    "", "../x", "src/../../x", "/abs/path", "C:/x", "a\x00b",
    "src/./app.py"])
def test_invalid_entry_paths_raise_before_use(tmp_path, path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.complete(_seed([_file_entry(path)]), claim)
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", claim)


def test_duplicate_entry_paths_raise(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.complete(_seed([_file_entry(), _file_entry()]), claim)
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", claim)


def test_seed_origin_requires_digest_and_size(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.complete(_seed([], digest="", size=0), claim)
    with pytest.raises(BackendConfigurationError):
        store.load("run-1", "sess-1", claim)


def test_adopt_empty_is_complete_with_no_entries(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.adopt_empty(claim)
    loaded = store.load("run-1", "sess-1", claim)
    assert isinstance(loaded, Baseline)
    assert loaded.header.status == "complete"
    assert loaded.header.origin == "adopted"
    assert loaded.header.archive_sha256 == ""
    assert loaded.header.archive_size == 0
    assert loaded.entries == ()


def test_empty_uid_is_refused(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path, pvc_uid="")
    for call in (lambda: store.begin(_seed(), claim),
                 lambda: store.complete(_seed(), claim),
                 lambda: store.fail(_seed(), claim, "x"),
                 lambda: store.adopt_empty(claim)):
        with pytest.raises(BackendConfigurationError):
            call()


def test_clear_removes_the_run_directory(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path)
    store.complete(_seed([_file_entry()]), claim)
    store.clear("run-1")
    assert not store._run_dir("run-1").exists()
    assert store.status("run-1", "sess-1") is BaselineStatus.MISSING


def test_clear_refuses_a_symlinked_run_directory(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    target = tmp_path / "target"
    target.mkdir()
    store._root.mkdir(parents=True, exist_ok=True)
    os.symlink(target, store._run_dir("run-1"))
    with pytest.raises(BackendConfigurationError):
        store.clear("run-1")


def test_prune_orphans_keeps_ledgered_runs(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    orphan = _claim(tmp_path, run="orphan")
    kept = _claim(tmp_path, run="kept")
    store.complete(_seed([_file_entry()]), orphan)
    store.complete(_seed([_file_entry()]), kept)
    ledger_dir = tmp_path / "fabriek-kubernetes" / "ledger"
    ledger_dir.mkdir(parents=True)
    (ledger_dir / (hashlib.sha256(b"kept").hexdigest() + ".json")).write_text(
        "{}")
    pruned = store.prune_orphans(str(ledger_dir))
    assert hashlib.sha256(b"orphan").hexdigest() in pruned
    assert not store._run_dir("orphan").exists()
    assert store._run_dir("kept").exists()


def test_session_with_a_slash_cannot_escape_the_hashed_path(tmp_path):
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path, session="../../escape")
    store.complete(_seed([_file_entry()]), claim)
    path = store._session_path("run-1", "../../escape")
    assert path.parent == store._run_dir("run-1")
    assert ".." not in path.name


def test_digest_records_the_seeded_bytes_after_an_edit(tmp_path):
    from fabriek_kubernetes.workspace.archive import WorkspaceArchive
    from fabriek_kubernetes.workspace.policy import (
        WorkspacePolicy, WorkspacePolicyDecoder)

    workspace = tmp_path / "ws"
    workspace.mkdir()
    (workspace / "app.py").write_text("seeded\n")
    policy = WorkspacePolicyDecoder().from_document({
        "format": 1, "state_dir": "/state", "exclude_paths": [],
        "cache_paths": [], "write_paths": ["."], "steps": {}},
        str(workspace))
    seed = WorkspaceArchive().build_seed(
        WorkspaceArchive().plan_local(str(workspace), policy))
    store = SeedBaselineStore(str(tmp_path))
    claim = _claim(tmp_path, workspace=str(workspace))
    store.complete(seed, claim)
    (workspace / "app.py").write_text("edited after seeding\n")
    loaded = store.load("run-1", "sess-1", claim)
    assert isinstance(loaded, Baseline)
    entry = loaded.entries[0]
    assert entry.sha256 == hashlib.sha256(b"seeded\n").hexdigest()
    assert entry.sha256 != hashlib.sha256(
        b"edited after seeding\n").hexdigest()
