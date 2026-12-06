"""Unit-5 sync-back runtime (code-gen step 6): shutil diff-copy, declared-rw
only, .git never touched. The run worktree is engine-owned (plan 073), so the
classification is conflict-free: additions, deletions, and modifications."""

import hashlib
import inspect
import os

import fabriek.backends.docker.sync_back as sb

from fabriek.backends.docker.sync_back import sync_back


def _digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _workspace(tmp_path):
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "src" / "a.py").write_text("orig-a")
    (ws / "src" / "b.py").write_text("orig-b")
    (ws / "tests").mkdir()
    (ws / "tests" / "t.py").write_text("orig-t")
    (ws / ".git").mkdir()
    (ws / ".git" / "HEAD").write_text("ref")
    return ws


def _export(tmp_path, ws):
    exp = tmp_path / "exp"
    exp.mkdir()
    for rel in ("src/a.py", "src/b.py", "tests/t.py"):
        src = ws / rel
        (exp / rel).parent.mkdir(parents=True, exist_ok=True)
        (exp / rel).write_text(src.read_text())
    return exp


def test_sync_back_has_no_conflict_surface():
    params = inspect.signature(sb.sync_back).parameters
    assert "baseline" not in params
    assert "merge_on_conflict" not in params
    assert not hasattr(sb, "merge_append_only")
    assert "conflicts" not in sb.SyncBackReport.__dataclass_fields__
    assert "merged_paths" not in sb.SyncBackReport.__dataclass_fields__
    assert "host_added_paths" not in sb.SyncBackReport.__dataclass_fields__
    assert "conflicts" not in sb.SyncPlan.__dataclass_fields__


def test_added_modified_deleted_sync_without_baseline(tmp_path):
    ws = _workspace(tmp_path)
    exp = _export(tmp_path, ws)
    (exp / "src" / "a.py").write_text("changed-a")       # modified
    (exp / "src" / "new.py").write_text("new")           # added
    (exp / "src" / "b.py").unlink()                      # deleted
    report = sync_back(exp, ws, ["src"])
    assert set(report.synced_paths) == {"src/a.py", "src/new.py", "src/b.py"}
    assert (ws / "src" / "a.py").read_text() == "changed-a"
    assert (ws / "src" / "new.py").read_text() == "new"
    assert not (ws / "src" / "b.py").exists()


def test_modified_export_wins_under_the_invariant(tmp_path):
    """The worktree is engine-owned, so a differing file is a modification,
    not a conflict: the export content lands."""
    ws = _workspace(tmp_path)
    exp = _export(tmp_path, ws)
    (exp / "src" / "a.py").write_text("agent-change")
    report = sync_back(exp, ws, ["src"])
    assert report.synced_paths == ("src/a.py",)
    assert (ws / "src" / "a.py").read_text() == "agent-change"


def test_git_never_touched(tmp_path):
    ws = _workspace(tmp_path)
    exp = _export(tmp_path, ws)
    # simulate an export-side .git that must never be copied back
    (exp / ".git").mkdir(exist_ok=True)
    (exp / ".git" / "HEAD").write_text("tampered")
    report = sync_back(exp, ws, ["."])
    assert ".git" not in report.synced_paths
    assert (ws / ".git" / "HEAD").read_text() == "ref"


def test_whole_tree_dot_syncs_back(tmp_path):
    """BR-4/BR-1.2: a ``.``-rw declaration syncs the whole (non-forbidden,
    non-cache) tree - the dev agent's code edits land in the real repo."""
    ws = _workspace(tmp_path)
    exp = _export(tmp_path, ws)
    (exp / "src" / "a.py").write_text("changed-a")        # modified
    (exp / "docs").mkdir()
    (exp / "docs" / "new.md").write_text("new")           # added under .
    report = sync_back(exp, ws, ["."])
    assert set(report.synced_paths) == {"src/a.py", "docs/new.md"}
    assert (ws / "src" / "a.py").read_text() == "changed-a"
    assert (ws / "docs" / "new.md").read_text() == "new"


def test_symlink_syncs_as_symlink_never_resolved(tmp_path):
    """A symlink the sandbox creates in a declared-rw path syncs back as a
    symlink, including a dangling one (whose target only makes sense inside
    the export). Resolving it against the host would crash or corrupt."""
    ws = _workspace(tmp_path)
    exp = _export(tmp_path, ws)
    (exp / "links").mkdir()
    (exp / "links" / "to-src").symlink_to("../src/a.py")
    (exp / "links" / "dangling").symlink_to("no-such-target")
    report = sync_back(exp, ws, declared_rw=["."])
    assert set(report.synced_paths) == {"links/to-src", "links/dangling"}
    assert (ws / "links" / "to-src").is_symlink()
    assert os.readlink(ws / "links" / "to-src") == "../src/a.py"
    assert (ws / "links" / "dangling").is_symlink()
    assert os.readlink(ws / "links" / "dangling") == "no-such-target"


def test_cache_not_deleted(tmp_path):
    """BR-3/F2: a bind-mounted cache is absent from the export but present in
    the real repo - a ``.``-rw sync-back must never classify it as a deletion
    and delete the real workspace's cache."""
    ws = _workspace(tmp_path)
    (ws / "node_modules").mkdir()
    (ws / "node_modules" / "dep.js").write_text("cache")
    exp = _export(tmp_path, ws)
    (exp / "node_modules").mkdir()  # pre-created empty cache mount target
    (exp / "src" / "a.py").write_text("changed-a")
    report = sync_back(exp, ws, ["."], cache_paths=["node_modules"])
    assert "node_modules/dep.js" not in report.synced_paths
    assert (ws / "node_modules" / "dep.js").read_text() == "cache"
    assert (ws / "src" / "a.py").read_text() == "changed-a"


class TestSyncExcludes:
    """028: declared sync-excludes are scratch - never copied into the export
    and never classified as an add/modify/delete."""

    def _ws(self, tmp_path):
        ws = _workspace(tmp_path)
        (ws / "src" / "proj" / "bin").mkdir(parents=True)
        (ws / "src" / "proj" / "bin" / "a.dll").write_text("bin-a")
        (ws / "src" / "proj" / "obj").mkdir(parents=True)
        (ws / "src" / "proj" / "obj" / "b.o").write_text("obj-b")
        return ws

    def test_literal_exclude_skips_all_buckets(self, tmp_path):
        ws = self._ws(tmp_path)
        exp = _export(tmp_path, ws)
        (exp / "qa" / ".artifacts").mkdir(parents=True)
        (exp / "qa" / ".artifacts" / "new").write_text("added")
        (exp / "qa" / ".artifacts" / "old").write_text("modified")
        (ws / "qa" / ".artifacts").mkdir(parents=True, exist_ok=True)
        (ws / "qa" / ".artifacts" / "deleted").write_text("gone")
        (exp / "qa" / ".artifacts" / "conflict").write_text("exp-move")
        (ws / "qa" / ".artifacts" / "conflict").write_text("real-move")
        report = sync_back(exp, ws, ["."], excludes=["qa/.artifacts"])
        assert all("qa/.artifacts" not in p for p in report.synced_paths)

    def test_wildcard_bin_obj_deep_nesting(self, tmp_path):
        ws = self._ws(tmp_path)
        exp = _export(tmp_path, ws)
        (exp / "src" / "proj" / "bin").mkdir(parents=True, exist_ok=True)
        (exp / "src" / "proj" / "obj").mkdir(parents=True, exist_ok=True)
        (exp / "src" / "proj" / "bin" / "new.dll").write_text("new")
        (exp / "src" / "proj" / "obj" / "new.o").write_text("new")
        (exp / "src" / "a.py").write_text("changed-a")
        report = sync_back(exp, ws, ["."],
                           excludes=["**/bin/**", "**/obj/**"])
        assert report.synced_paths == ("src/a.py",)
        assert not (ws / "src" / "proj" / "bin" / "new.dll").exists()
        assert not (ws / "src" / "proj" / "obj" / "new.o").exists()

    def test_host_side_drift_is_excluded(self, tmp_path):
        """028: host-side obj/bin drift is excluded from both snapshots, so it
        never syncs, deletes, or conflicts."""
        ws = self._ws(tmp_path)
        exp = _export(tmp_path, ws)
        (ws / "src" / "proj" / "bin" / "a.dll").write_text("host-drift")
        (exp / "src" / "a.py").write_text("agent-change")
        report = sync_back(exp, ws, ["."],
                           excludes=["**/bin/**", "**/obj/**"])
        assert report.synced_paths == ("src/a.py",)

    def test_star_spans_separators(self, tmp_path):
        ws = _workspace(tmp_path)
        exp = _export(tmp_path, ws)
        (exp / "src" / "proj").mkdir(parents=True, exist_ok=True)
        (exp / "src" / "proj" / "x.dll").write_text("new")
        (exp / "root.dll").write_text("new")
        report = sync_back(exp, ws, ["."], excludes=["*.dll"])
        assert report.synced_paths == ()

    def test_plan_sync_back_deterministic_with_excludes(self):
        changes = {
            "src/a.py": "modified",
            "src/bin/x.dll": "modified",
            "src/bin/y.dll": "added",
            "src/obj/z.o": "deleted",
        }
        kwargs = dict(declared_rw=["."], excludes=["**/bin/**", "**/obj/**"])
        a = sb.plan_sync_back(changes, **kwargs)
        b = sb.plan_sync_back(changes, **kwargs)
        assert a == b
        assert a.to_copy == ("src/a.py",)
        assert a.to_delete == ()
