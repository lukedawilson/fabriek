"""Unit-14: the public module ships in the main distribution and is isolated."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]

MINIMAL_PLUGIN = """\
import asyncio
import os
import signal
import subprocess

from fabriek.plugin import (
    API_VERSION,
    BackendCapabilities,
    BackendResult,
    ExportReport,
    LogEvent,
    PreparedWorkspace,
)


def _kill_group(process):
    try:
        os.killpg(os.getpgid(process.pid), signal.SIGTERM)
    except OSError:
        pass


class Session:
    backend_name = "minimal"

    def __init__(self):
        self._events = []
        self._sequence = 0
        self._root = None
        self._process = None

    def _emit(self, message):
        self._sequence += 1
        self._events.append(
            LogEvent(sequence=self._sequence, message=message))

    async def logs(self):
        for event in list(self._events):
            yield event

    async def prepare(self, request):
        self._root = request.workspace
        self._emit("prepared")
        return PreparedWorkspace(root=self._root)

    async def provision(self, command, env):
        self._emit("provisioned")

    async def execute(self, request):
        timeout = request.timeout or 10
        process = subprocess.Popen(
            request.command, shell=True, cwd=self._root,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)
        self._process = process
        try:
            try:
                out, err = await asyncio.to_thread(
                    process.communicate, timeout=timeout)
                return BackendResult(
                    exit_code=process.returncode, stdout=out, stderr=err,
                    backend_name=self.backend_name)
            except subprocess.TimeoutExpired:
                await asyncio.to_thread(_kill_group, process)
                try:
                    out, err = await asyncio.to_thread(
                        process.communicate, timeout=5)
                except subprocess.TimeoutExpired:
                    out, err = "", ""
                return BackendResult(
                    exit_code=None, stdout=out or "", stderr=err or "",
                    timed_out=True, backend_name=self.backend_name)
        finally:
            if self._process is process:
                self._process = None

    async def export(self, request):
        return ExportReport(exported=True)

    async def cancel(self, reason):
        process = self._process
        if process is not None and process.poll() is None:
            _kill_group(process)

    async def close(self):
        self._emit("closed")


class Provider:
    name = "minimal"
    api_version = API_VERSION
    capabilities = BackendCapabilities()

    def open(self, request):
        return Session()
"""


def _run(argv, *, cwd):
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                          timeout=300)


@pytest.fixture(scope="session")
def built_wheel(tmp_path_factory):
    import importlib.util

    if importlib.util.find_spec("setuptools") is None:
        pytest.skip("setuptools (dev extra) builds the wheel without isolation")
    out = tmp_path_factory.mktemp("wheel")
    proc = _run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                 "--no-build-isolation", "-w", str(out)], cwd=REPO)
    assert proc.returncode == 0, f"wheel build failed:\n{proc.stdout}\n{proc.stderr}"
    wheels = list(out.glob("*.whl"))
    assert len(wheels) == 1
    return wheels[0]


def test_public_package_lives_under_the_main_src_tree():
    plugin = REPO / "src" / "fabriek" / "plugin"
    assert (plugin / "__init__.py").is_file()
    assert (plugin / "contract.py").is_file()
    assert (plugin / "conformance.py").is_file()


def test_pyproject_discovers_packages_from_src():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert '[tool.setuptools.packages.find]' in text
    assert 'where = ["src"]' in text


def test_importing_fabriek_plugin_pulls_in_no_internal_package():
    code = (
        "import sys\n"
        "import fabriek.plugin\n"
        "bad = [name for name in sys.modules\n"
        "       if name.startswith('fabriek.') and\n"
        "       name.split('.')[1] in {'core', 'engine', 'backends', 'viz',\n"
        "                              'reporting'}]\n"
        "print(','.join(sorted(bad)))\n"
        "raise SystemExit(1 if bad else 0)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


def test_public_module_imports_from_a_clean_interpreter():
    code = (
        "from fabriek.plugin import API_VERSION, PluginConfig, run_conformance\n"
        "assert API_VERSION == 1\n"
        "assert dict(PluginConfig({'k': 'v'})) == {'k': 'v'}\n"
        "assert callable(run_conformance)\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)


def test_built_wheel_contains_the_public_plugin_package(built_wheel):
    import zipfile

    with zipfile.ZipFile(built_wheel) as archive:
        names = set(archive.namelist())
    for expected in ("fabriek/plugin/__init__.py",
                     "fabriek/plugin/contract.py",
                     "fabriek/plugin/conformance.py",
                     "fabriek/plugins/local/provider.py",
                     "fabriek/plugins/local/session.py"):
        assert expected in names, expected


def test_wheel_installs_into_a_clean_venv_and_loads_a_minimal_plugin(
        built_wheel, tmp_path):
    """The published wheel contains a self-sufficient ``fabriek.plugin``: a
    clean venv, no source on the path, and a minimal third-party plugin that
    imports only the installed public module and passes conformance."""
    venv_dir = tmp_path / "venv"
    created = _run([sys.executable, "-m", "venv", str(venv_dir)], cwd=tmp_path)
    assert created.returncode == 0, created.stderr
    if os.name == "nt":
        python = venv_dir / "Scripts" / "python.exe"
    else:
        python = venv_dir / "bin" / "python"

    installed = _run(
        [str(python), "-m", "pip", "install", "--no-index", "--no-deps",
         str(built_wheel)], cwd=tmp_path)
    assert installed.returncode == 0, installed.stderr

    (tmp_path / "minimal_plugin.py").write_text(MINIMAL_PLUGIN,
                                                encoding="utf-8")
    code = (
        "import sys\n"
        "import minimal_plugin\n"
        "from fabriek.plugin import API_VERSION, run_conformance\n"
        "assert API_VERSION == 1\n"
        "result = run_conformance(minimal_plugin.Provider)\n"
        "assert result.passed, result.failures\n"
        "bad = [n for n in sys.modules if n.startswith('fabriek.') and\n"
        "       n.split('.')[1] in {'core', 'engine', 'backends', 'viz',\n"
        "                            'reporting'}]\n"
        "assert not bad, bad\n"
    )
    env = {key: value for key, value in os.environ.items()
           if key not in {"PYTHONPATH", "PYTHONHOME"}}
    proc = subprocess.run([str(python), "-c", code], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
