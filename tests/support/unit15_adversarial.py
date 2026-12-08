"""Shared adversarial validation support for unit 15.

Everything here is test-only: Hypothesis settings read from the environment,
generated teardown and link-graph models, subprocess lock helpers, and job
controls that make a pod resolution window reachable.
"""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path

from hypothesis import strategies as st

EXAMPLES = int(os.environ.get("FABRIEK_ADVERSARIAL_EXAMPLES", "25"))
STATEFUL_STEPS = int(os.environ.get("FABRIEK_ADVERSARIAL_STATEFUL_STEPS", "15"))
LOCK_ROUNDS = int(os.environ.get("FABRIEK_ADVERSARIAL_LOCK_ROUNDS", "10"))

PLUGIN_SRC = str(Path(__file__).resolve().parents[2] / "plugins" /
                 "fabriek-kubernetes" / "src")


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (PLUGIN_SRC if not existing
                         else PLUGIN_SRC + os.pathsep + existing)
    return env


def wait_for_file(path: Path, *, timeout: float = 10.0,
                  process: subprocess.Popen | None = None) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.is_file():
            return
        if process is not None and process.poll() is not None:
            raise AssertionError(
                f"child exited before writing {path.name}: "
                f"{process.returncode}")
        time.sleep(0.01)
    raise AssertionError(f"{path.name} did not appear within {timeout}s")


def spawn_barrier_child(state_dir: Path, scope: str, result: Path,
                        release: Path) -> subprocess.Popen:
    script = (
        "import os, sys, time\n"
        "from fabriek_kubernetes.recovery import RecoveryLedger\n"
        "from fabriek.plugin import BackendExecutionError\n"
        "ledger = RecoveryLedger(sys.argv[1])\n"
        "try:\n"
        "    ledger.acquire_scope(sys.argv[2])\n"
        "except BackendExecutionError:\n"
        "    open(sys.argv[3], 'w').write('loser')\n"
        "    raise SystemExit(0)\n"
        "open(sys.argv[3], 'w').write('winner')\n"
        "deadline = time.monotonic() + 30.0\n"
        "while not os.path.exists(sys.argv[4]) and time.monotonic() < deadline:\n"
        "    time.sleep(0.01)\n"
    )
    return subprocess.Popen(
        [sys.executable, "-c", script, str(state_dir), scope, str(result),
         str(release)], env=child_env())


def spawn_holder_child(state_dir: Path, scope: str,
                       marker: Path) -> subprocess.Popen:
    script = (
        "import sys, time\n"
        "from fabriek_kubernetes.recovery import RecoveryLedger\n"
        "ledger = RecoveryLedger(sys.argv[1])\n"
        "ledger.acquire_scope(sys.argv[2])\n"
        "open(sys.argv[3], 'w').write(str(__import__('os').getpid()))\n"
        "time.sleep(30)\n"
    )
    return subprocess.Popen(
        [sys.executable, "-c", script, str(state_dir), scope, str(marker)],
        env=child_env())


@dataclass(frozen=True)
class TeardownCase:
    has_pod: bool
    pod_terminates: bool
    failure: str
    export_completed: bool
    abandoned: bool
    same_session: bool = False


teardown_cases = st.builds(
    TeardownCase,
    has_pod=st.booleans(),
    pod_terminates=st.booleans(),
    failure=st.sampled_from(["none", "job", "pod", "secret", "netpol"]),
    export_completed=st.booleans(),
    abandoned=st.booleans(),
    same_session=st.booleans())


@dataclass(frozen=True)
class ProxyCase:
    """One generated proxy-prune case: label shape and first delete failure."""

    label_mode: str
    failure: str = "none"


proxy_cases = st.builds(
    ProxyCase,
    label_mode=st.sampled_from(["stale", "active", "missing", "mixed"]),
    failure=st.sampled_from(
        ["none", "deployment", "service", "configmap", "pod_stuck"]))


@dataclass(frozen=True)
class LinkOp:
    kind: str
    rel: str
    target: str = ""


_FILE_OPS = [
    LinkOp("file", "a.txt", "A"),
    LinkOp("file", "b.txt", "B"),
    LinkOp("file", "d/c.txt", "C"),
]
_LINK_OPS = [
    LinkOp("symlink", "l", "a.txt"),
    LinkOp("symlink", "l", "missing.txt"),
    LinkOp("symlink", "d/l", "../a.txt"),
    LinkOp("symlink", "l", "."),
    LinkOp("symlink", "d", "."),
    LinkOp("hardlink", "h", "a.txt"),
    LinkOp("hardlink", "h", "h2"),
    LinkOp("hardlink", "h2", "h"),
    LinkOp("hardlink", "h", "l"),
    LinkOp("hardlink", "h", "d/c.txt"),
    LinkOp("hardlink", "h", "realfile.txt"),
    LinkOp("hardlink", "h", "missing.txt"),
    LinkOp("hardlink", "h", "d"),
]
_LINK_OP_CHOICES = st.sampled_from(_FILE_OPS + _LINK_OPS)
link_ops = st.lists(_LINK_OP_CHOICES, max_size=4)


def make_archive(ops: list[LinkOp]):
    from fabriek_kubernetes.workspace.transfer import ExportArchive

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for op in ops:
            if op.kind == "file":
                data = op.target.encode()
                info = tarfile.TarInfo(op.rel)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            elif op.kind == "symlink":
                info = tarfile.TarInfo(op.rel)
                info.type = tarfile.SYMTYPE
                info.linkname = op.target
                tar.addfile(info)
            else:
                info = tarfile.TarInfo(op.rel)
                info.type = tarfile.LNKTYPE
                info.linkname = op.target
                tar.addfile(info)
    raw = buffer.getvalue()
    return ExportArchive(stream=io.BytesIO(raw), entries=(), size_bytes=len(raw))


def prepare_workspace(root: Path) -> Path:
    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    (workspace / "realfile.txt").write_text("R")
    return workspace


def snapshot(workspace: Path) -> dict[str, tuple]:
    state: dict[str, tuple] = {}
    for path in sorted(workspace.rglob("*")):
        rel = path.relative_to(workspace).as_posix()
        if path.is_symlink():
            state[rel] = ("symlink", os.readlink(path))
        elif path.is_file():
            stat = path.stat()
            state[rel] = ("file", path.read_bytes(), stat.st_ino,
                          stat.st_mode & 0o777)
        elif path.is_dir():
            state[rel] = ("dir",)
    return state


def run_link_graph(root: Path, ops: list[LinkOp]):
    from fabriek_kubernetes.workspace.export import ExportMirror
    from fabriek_kubernetes.workspace.policy import WorkspacePolicy

    workspace = prepare_workspace(root)
    policy = WorkspacePolicy(format=1, state_dir=str(root / "state"),
                             exclude_paths=(".git",), write_paths=(".",))
    before = snapshot(workspace)
    expected_error = None
    try:
        expected_mirror(workspace, ops)
    except OracleError as exc:
        expected_error = exc.error_class
    error = None
    try:
        ExportMirror().apply(make_archive(ops),
                             ExportMirror().plan(str(workspace), policy))
    except Exception as exc:  # noqa: BLE001 - the test classifies by type name
        error = type(exc).__name__
    after = snapshot(workspace)
    return workspace, before, after, error, expected_error


def _ancestors(rel: str) -> list[str]:
    parts = rel.split("/")
    return ["/".join(parts[:index]) for index in range(1, len(parts))]


class _Oracle:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self.files: dict[str, str] = {}
        self.symlinks: dict[str, str] = {}
        self.hardlinks: dict[str, str] = {}
        self.implied: set[str] = set()

    def fail(self, kind: str) -> None:
        raise OracleError(kind)

    def resolve_symlink(self, base: str, target: str,
                        stack: tuple[str, ...]) -> str:
        if target.startswith("/"):
            self.fail("BackendConfigurationError")
        current = base.split("/") if base else []
        parts = target.split("/")
        index = 0
        while index < len(parts):
            part = parts[index]
            index += 1
            if part in ("", "."):
                continue
            if part == "..":
                if not current:
                    self.fail("BackendConfigurationError")
                current.pop()
                continue
            candidate = "/".join([*current, part])
            if candidate in self.symlinks:
                if candidate in stack:
                    self.fail("BackendConfigurationError")
                linked = self.resolve_symlink(
                    "/".join(candidate.split("/")[:-1]),
                    self.symlinks[candidate], (*stack, candidate))
                parts = (linked.split("/") if linked else []) + parts[index:]
                index = 0
                current = []
                continue
            current.append(part)
        return "/".join(current)

    def resolve_hardlink(self, source: str, stack: tuple[str, ...]) -> str:
        resolved = self.resolve_symlink("", source, ())
        if resolved in self.hardlinks:
            if resolved in stack:
                self.fail("BackendConfigurationError")
            return self.resolve_hardlink(self.hardlinks[resolved],
                                         (*stack, resolved))
        if resolved in self.files:
            return resolved
        path = self.workspace / resolved
        if resolved in self.implied and not path.exists():
            self.fail("BackendExecutionError")
        if path.is_symlink():
            real = path.resolve()
            try:
                real_rel = real.relative_to(self.workspace.resolve()).as_posix()
            except ValueError:
                self.fail("BackendConfigurationError")
            if real.is_dir():
                self.fail("BackendExecutionError")
            if not real.is_file():
                self.fail("BackendExecutionError")
            return real_rel
        if path.is_dir():
            self.fail("BackendExecutionError")
        if not path.is_file():
            self.fail("BackendExecutionError")
        return resolved


class OracleError(Exception):
    def __init__(self, error_class: str) -> None:
        super().__init__(error_class)
        self.error_class = error_class


def oracle(workspace: Path, ops: list[LinkOp]):
    graph = _Oracle(workspace)
    for op in ops:
        if op.rel in graph.files or op.rel in graph.symlinks or \
                op.rel in graph.hardlinks:
            graph.fail("BackendConfigurationError")
        if op.kind == "file":
            graph.files[op.rel] = op.target
        elif op.kind == "symlink":
            graph.symlinks[op.rel] = op.target
        else:
            graph.hardlinks[op.rel] = op.target
    for rel in (*graph.files, *graph.symlinks, *graph.hardlinks):
        graph.implied.update(_ancestors(rel))
    links = set(graph.symlinks) | set(graph.hardlinks)
    for rel in (*graph.files, *graph.symlinks, *graph.hardlinks):
        for ancestor in _ancestors(rel):
            if ancestor in links:
                graph.fail("BackendConfigurationError")
        if rel in graph.implied:
            graph.fail("BackendConfigurationError")
    for rel, target in graph.symlinks.items():
        resolved = graph.resolve_symlink(
            "/".join(rel.split("/")[:-1]), target, (rel,))
        if resolved:
            real = (workspace / resolved).resolve()
            try:
                real.relative_to(workspace.resolve())
            except ValueError:
                graph.fail("BackendConfigurationError")
    for rel, source in graph.hardlinks.items():
        graph.resolve_hardlink(source, (rel,))
    return graph


def expected_mirror(workspace: Path, ops: list[LinkOp]) -> dict[str, tuple]:
    graph = oracle(workspace, ops)
    state = snapshot(workspace)
    for rel, content in graph.files.items():
        state[rel] = ("file", content.encode(), None, 0o644)
    for rel, target in graph.symlinks.items():
        state[rel] = ("symlink", target)
    order: list[str] = []
    seen: set[str] = set()

    def visit(rel: str) -> None:
        if rel in seen:
            return
        seen.add(rel)
        source = graph.hardlinks[rel]
        if source in graph.hardlinks:
            visit(source)
        order.append(rel)

    for rel in graph.hardlinks:
        visit(rel)
    for rel in order:
        source = graph.resolve_hardlink(graph.hardlinks[rel], (rel,))
        state[rel] = ("hard", source)
    return state


def compare_mirror(workspace: Path, before: dict[str, tuple],
                   expected: dict[str, tuple]) -> None:
    after = snapshot(workspace)
    assert set(after) == set(expected), (set(after), set(expected))
    for rel, want in expected.items():
        got = after[rel]
        if want[0] == "file":
            assert got[0] == "file", (rel, got)
            assert got[1] == want[1], rel
            if len(want) > 3 and want[3] is not None:
                assert got[3] == want[3], rel
        elif want[0] == "symlink":
            assert got == ("symlink", want[1]), (rel, got)
        elif want[0] == "hard":
            assert got[0] == "file", (rel, got)
            source = workspace / want[1]
            assert got[2] == source.stat().st_ino, rel
        else:
            assert got[0] == want[0], (rel, got)
    for rel, want in before.items():
        if rel in expected:
            continue
        assert after.get(rel) == want, rel


class _JobControl:
    def __init__(self, gateway, apply) -> None:
        self._gateway = gateway
        self._apply = apply
        self._original = None

    def __enter__(self):
        self._original = self._gateway.create_job

        def create(manifest):
            self._original(manifest)
            self._apply(manifest)

        self._gateway.create_job = create
        return self

    def __exit__(self, *exc_info):
        self._gateway.create_job = self._original
        return False


class NoPod(_JobControl):
    def __init__(self, gateway) -> None:
        def apply(manifest):
            name = manifest["metadata"]["name"]
            gateway.drop_pod(name + "-pod", manifest["metadata"]["namespace"])

        super().__init__(gateway, apply)


class LateReady(_JobControl):
    def __init__(self, gateway) -> None:
        def apply(manifest):
            name = manifest["metadata"]["name"]
            gateway.set_pod_not_ready(name + "-pod",
                                      manifest["metadata"]["namespace"])

        super().__init__(gateway, apply)
