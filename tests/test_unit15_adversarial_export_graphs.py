"""Unit-15 adversarial: complete link-graph preflight against a two-sided oracle."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, example, given, settings

sys.path.insert(0, str(Path(__file__).resolve().parent / "support"))

from fabriek_kubernetes.workspace.export import ExportMirror  # noqa: E402
from fabriek_kubernetes.workspace.policy import WorkspacePolicy  # noqa: E402
from unit15_adversarial import (  # noqa: E402
    EXAMPLES,
    LinkOp,
    compare_mirror,
    expected_mirror,
    link_ops,
    make_archive,
    run_link_graph,
)

_SETTINGS = settings(
    max_examples=EXAMPLES, deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture])


@_SETTINGS
@given(ops=link_ops)
def test_generated_link_graphs_match_the_two_sided_oracle(ops, tmp_path):
    root = Path(tempfile.mkdtemp(dir=tmp_path))
    workspace, before, after, error, expected_error = run_link_graph(
        root, ops)
    if expected_error is not None:
        assert error == expected_error, (ops, error, expected_error)
        assert after == before
        return
    assert error is None, (ops, error)
    compare_mirror(workspace, before, expected_mirror(workspace, ops))


def test_rejected_graph_leaves_the_mirror_unchanged(tmp_path):
    bad_graphs = [
        [LinkOp("hardlink", "h", "h2"), LinkOp("hardlink", "h2", "h")],
        [LinkOp("file", "a/b.txt", "new"), LinkOp("symlink", "a", ".")],
        [LinkOp("hardlink", "h", "missing.txt")],
        [LinkOp("symlink", "a", "."),
         LinkOp("hardlink", "a/evil", "a/missing")],
    ]
    for index, ops in enumerate(bad_graphs):
        workspace, before, after, error, expected_error = run_link_graph(
            tmp_path / str(index), ops)
        assert expected_error is not None
        assert error == expected_error, (ops, error, expected_error)
        assert after == before


@given(ops=link_ops)
@example(ops=[LinkOp("hardlink", "h", "h2"),
              LinkOp("hardlink", "h2", "h")])
@example(ops=[LinkOp("file", "a/b.txt", "new"),
              LinkOp("symlink", "a", ".")])
@example(ops=[LinkOp("hardlink", "h", "missing.txt")])
@example(ops=[LinkOp("symlink", "a", "."),
              LinkOp("hardlink", "a/evil", "a/missing")])
@_SETTINGS
def test_generated_rejections_classify_consistently(ops, tmp_path):
    root = Path(tempfile.mkdtemp(dir=tmp_path))
    _workspace, _before, _after, error, expected_error = run_link_graph(
        root, ops)
    if expected_error is not None:
        assert error == expected_error, (ops, error, expected_error)


def test_an_explicit_policy_rejection_leaves_existing_files_unchanged(tmp_path):
    from fabriek.plugin import BackendConfigurationError

    workspace = tmp_path / "workspace"
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "a.txt").write_text("old")
    (workspace / "outside.txt").write_text("outside")
    policy = WorkspacePolicy(format=1, state_dir=str(tmp_path / "state"),
                             exclude_paths=(".git",), write_paths=("src",))
    ops = [LinkOp("file", "src/a.txt", "new"),
           LinkOp("hardlink", "src/h", "outside.txt")]
    try:
        ExportMirror().apply(make_archive(ops),
                             ExportMirror().plan(str(workspace), policy))
    except BackendConfigurationError:
        pass
    else:  # pragma: no cover
        raise AssertionError("a source outside the write policy must reject")
    assert (workspace / "src" / "a.txt").read_text() == "old"
    assert not (workspace / "src" / "h").exists()
