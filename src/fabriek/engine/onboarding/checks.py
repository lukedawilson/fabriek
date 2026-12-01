"""Host-side doctor checks and the default probe implementation.

Network boundaries (PyPI, image registries, service reachability) are the
only probes a test may replace; everything else runs real.
"""

from __future__ import annotations

import importlib
import json
import os
import shutil
import socket
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from importlib import util as importlib_util
from pathlib import Path

import yaml

from fabriek.core.profiles import Profile, ProfileError, parse_version

from ..copilot_auth import TOKEN_PATH, read_token

__all__ = ["Check", "HostProbes", "collect_checks"]

ENV_WHITELIST = frozenset({".env.example", ".env.template", ".env.sample"})
MIN_API = (1, 43)
PYPI_URL = "https://pypi.org/pypi/fabriek/json"
FIX_UPGRADE = "run fabriek upgrade"


@dataclass(frozen=True)
class Check:
    name: str
    severity: str
    ok: bool
    message: str = ""
    fix_text: str = ""
    fix_cmd: str = ""
    fix_safe: bool = False


class HostProbes:
    """Real host-side probes. Tests replace this object, never the checks."""

    def docker_present(self) -> bool:
        return shutil.which("docker") is not None

    def daemon_info(self) -> tuple[bool, str, str, str]:
        try:
            api = subprocess.run(
                ["docker", "version", "--format", "{{.Server.APIVersion}}"],
                capture_output=True, text=True, check=False)
            info = subprocess.run(
                ["docker", "info", "--format", "{{.OSType}}"],
                capture_output=True, text=True, check=False)
        except OSError as exc:
            return (False, "", "", str(exc))
        if api.returncode != 0:
            return (False, "", "", (api.stderr or "daemon unreachable").strip())
        if info.returncode != 0:
            return (False, api.stdout.strip(), "",
                    (info.stderr or "daemon unreachable").strip())
        return (True, api.stdout.strip(), info.stdout.strip(), "")

    def image_ok(self, image: str) -> bool:
        result = subprocess.run(
            ["docker", "manifest", "inspect", image],
            capture_output=True, text=True, check=False)
        return result.returncode == 0

    def git_repo(self, workspace: Path) -> bool:
        return (workspace / ".git").exists()

    def latest_release(self) -> str | None:
        try:
            with urllib.request.urlopen(PYPI_URL, timeout=10) as response:
                payload = json.load(response)
        except Exception:
            return None
        versions = [
            str(candidate) for candidate in (payload.get("releases") or {})
            if _parseable(str(candidate))
        ]
        if versions:
            return max(versions, key=parse_version)
        version = (payload.get("info") or {}).get("version")
        return str(version) if version else None

    def service_reachable(self, host: str, port: int) -> bool:
        try:
            with socket.create_connection((host, port), timeout=2):
                return True
        except OSError:
            return False

    def command_ok(self, command: str) -> bool:
        result = subprocess.run(command, shell=True, capture_output=True,
                                text=True, check=False)
        return result.returncode == 0

    def git_identity(self) -> tuple[bool, str]:
        values: dict[str, str] = {}
        missing: list[str] = []
        for key in ("user.name", "user.email"):
            try:
                result = subprocess.run(
                    ["git", "config", key], capture_output=True, text=True,
                    check=False)
            except OSError as exc:
                return (False, f"git not runnable: {exc}")
            values[key] = result.stdout.strip()
            if result.returncode != 0 or not values[key]:
                missing.append(key)
        if missing:
            return (False, "git identity not configured: "
                    + ", ".join(missing))
        return (True, "git identity configured")

    def copilot_token(self) -> str:
        return read_token()

    def extension_imports(self, refs: list[str], extensions_dir: str
                          ) -> list[tuple[str, str]]:
        ext_path = str(Path(extensions_dir).expanduser().resolve())
        added = ext_path not in sys.path
        if added:
            sys.path.insert(0, ext_path)
        failures: list[tuple[str, str]] = []
        try:
            for ref in refs:
                module_name, sep, class_name = ref.partition(":")
                if not sep or not module_name or not class_name:
                    failures.append((
                        ref, f"invalid extension ref {ref!r} - expected "
                             "'module:Class'"))
                    continue
                try:
                    importlib.import_module(module_name)
                except Exception as exc:
                    failures.append((ref, f"{type(exc).__name__}: {exc}"))
        finally:
            if added and ext_path in sys.path:
                sys.path.remove(ext_path)
        return failures

    def run_fix(self, command: str) -> int:
        return subprocess.run(command, shell=True, check=False).returncode


def _hard(name: str, ok: bool, message: str = "",
          fix_text: str = "") -> Check:
    return Check(name, "hard", ok, message, fix_text)


def _warn(name: str, ok: bool, message: str = "",
          fix_text: str = "") -> Check:
    return Check(name, "warn", ok, message, fix_text)


def _action(name: str, ok: bool, message: str = "", fix_text: str = "",
            fix_cmd: str = "", fix_safe: bool = False) -> Check:
    return Check(name, "action", ok, message, fix_text, fix_cmd, fix_safe)


def _parseable(text: str) -> bool:
    try:
        parse_version(text)
    except ProfileError:
        return False
    return True


def _api_at_least(api: str) -> bool:
    try:
        parts = tuple(int(p) for p in api.split(".")[:2])
    except ValueError:
        return False
    return parts >= MIN_API


def _env_files(workspace: Path) -> list[str]:
    if not workspace.is_dir():
        return []
    return sorted(
        entry.name for entry in workspace.iterdir()
        if entry.name.startswith(".env") and entry.name not in ENV_WHITELIST)


def _read_compose_services(workspace: Path) -> list[tuple[str, int]]:
    for name in ("docker-compose.yml", "docker-compose.yaml"):
        path = workspace / name
        if not path.is_file():
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError:
            return []
        found: list[tuple[str, int]] = []
        for service, spec in (data.get("services") or {}).items():
            for port in (spec or {}).get("ports") or []:
                text = str(port).split("/")[0]
                host_port = text.split(":")[-1]
                try:
                    found.append((str(service), int(host_port)))
                except ValueError:
                    continue
        return found
    return []


def _copilot_shaped(llm) -> bool:
    spec = llm.api_key_secret
    if spec is None or spec.from_ != "file":
        return False
    return Path(spec.key).expanduser() == TOKEN_PATH.expanduser()


def _pipeline_uses_copilot_token(pipeline) -> bool:
    configs = [pipeline.llm, *pipeline.llms.values()]
    return any(_copilot_shaped(config) for config in configs)


def _extension_path(module_name: str, extensions_dir: str) -> Path | None:
    base = Path(extensions_dir).expanduser()
    rel = module_name.replace(".", os.sep)
    for candidate in (base / f"{rel}.py", base / rel):
        if candidate.exists():
            return candidate
    return None


def _action_checks(pipeline, probes: HostProbes) -> list[Check]:
    checks: list[Check] = []

    if _pipeline_uses_copilot_token(pipeline):
        try:
            probes.copilot_token()
        except Exception as exc:
            checks.append(_action("copilot-token", False, str(exc),
                                  "run fabriek copilot-login"))
        else:
            checks.append(_action("copilot-token", True,
                                  "Copilot token readable"))

    if pipeline.extensions:
        for ref, error in probes.extension_imports(
                pipeline.extensions, pipeline.extensions_dir):
            module_name = ref.partition(":")[0]
            path = _extension_path(module_name, pipeline.extensions_dir)
            if path is not None:
                checks.append(_action(
                    f"extension:{ref}", False,
                    f"extension {ref} failed to import: {error}",
                    f"repair the file-drop extension {path} and re-run "
                    "fabriek doctor"))
            else:
                checks.append(_action(
                    f"extension:{ref}", False,
                    f"extension {ref} is not importable: {error}",
                    f"run 'pipx inject fabriek {module_name}' (pip-installed "
                    f"extension) or place '{module_name}.py' in "
                    f"{Path(pipeline.extensions_dir).expanduser()} "
                    "(file-drop extension)",
                    fix_cmd=f"pipx inject fabriek {module_name}",
                    fix_safe=True))
    return checks


def collect_checks(profile: Profile | None, pipeline, installed: str,
                   fast: bool, *, workspace: Path | None = None,
                   probes: HostProbes | None = None) -> list[Check]:
    workspace = Path(workspace or Path.cwd()).resolve()
    probes = probes or HostProbes()
    checks: list[Check] = []

    checks.append(_hard(
        "engine",
        bool(installed) and importlib_util.find_spec("fabriek")
        is not None,
        "engine package importable" if installed else "engine version unreadable"))

    pin_path = workspace / "fabriek" / ".engine-version"
    pin = (pin_path.read_text(encoding="utf-8").strip()
           if pin_path.is_file() else None)
    if pin is None:
        checks.append(_hard(
            "pin", False, f"no engine pin file at {pin_path}",
            FIX_UPGRADE))
    else:
        checks.append(_hard(
            "pin", pin == installed,
            f"installed {installed}, pin {pin}",
            FIX_UPGRADE))
        latest = probes.latest_release()
        if latest is None:
            checks.append(_hard("pin-latest", True,
                                "latest release not reachable; skipped"))
        else:
            try:
                behind = parse_version(pin) < parse_version(latest)
            except ProfileError:
                behind = False
            checks.append(_hard(
                "pin-latest", not behind,
                f"pin {pin} is behind latest release {latest}",
                FIX_UPGRADE))

    present = probes.docker_present()
    checks.append(_hard(
        "runtime", present,
        "docker is on PATH" if present else "docker is not on PATH",
        "install a compliant container engine (OrbStack, Colima, podman)"))
    ok, api, ostype, error = probes.daemon_info()
    checks.append(_hard("daemon", ok,
                        "daemon reachable" if ok else (error or "daemon unreachable"),
                        "start the container engine"))
    checks.append(_hard(
        "api-version", ok and _api_at_least(api),
        f"engine API {api}" if ok else "engine API unavailable",
        "upgrade to a compliant engine (API >= 1.43)"))
    checks.append(_hard(
        "ostype", ok and ostype.lower() == "linux",
        f"daemon OSType {ostype}" if ok else "daemon OSType unavailable",
        "run a Linux container engine (or WSL2 on Windows)"))

    git_ok = probes.git_repo(workspace)
    checks.append(_hard(
        "workspace", git_ok,
        "workspace is a git repo" if git_ok else "workspace is not a git repo",
        "git init the workspace before running the loop"))

    env_files = _env_files(workspace)
    checks.append(_hard(
        "env-files", not env_files,
        "no .env* files" if not env_files
        else "refused .env* files: " + ", ".join(env_files),
        "move secrets to the host environment"))

    git_ok, git_message = probes.git_identity()
    checks.append(_action(
        "git-identity", git_ok, git_message,
        'set it with: git config --global user.name "Your Name" && '
        'git config --global user.email "you@example.com"'))

    if not fast and pipeline is not None and pipeline.isolation is not None:
        image = pipeline.isolation.image
        if image:
            checks.append(_hard(
                "image", probes.image_ok(image),
                f"image pullable: {image}",
                "publish the image or fix isolation.image"))

    if profile is not None:
        for entry in profile.doctor_checks:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name", "profile-check"))
            command = entry.get("command")
            if command is None:
                continue
            checks.append(_warn(
                f"profile:{name}", probes.command_ok(str(command)),
                f"profile probe failed: {command}",
                "install the missing toolchain"))
        for premise in profile.premise_files:
            exists = (workspace / premise.path).exists()
            checks.append(_warn(
                f"premise:{premise.path}", exists,
                f"missing premise file: {premise.path}",
                "re-run fabriek init or restore the file"))

    if pipeline is not None:
        key_env = pipeline.llm.api_key_env
        if key_env is not None:
            checks.append(_warn(
                f"llm-key:{key_env}", bool(os.environ.get(key_env)),
                f"LLM key env var not set: {key_env}",
                f"export {key_env}=..."))
        for ref, spec in pipeline.secrets.items():
            checks.append(_warn(
                f"secret:{ref}", bool(os.environ.get(spec.key)),
                f"secret env var not set: {spec.key}",
                f"export {spec.key}=..."))

        checks.extend(_action_checks(pipeline, probes))

    if not fast:
        for service, port in _read_compose_services(workspace):
            reachable = probes.service_reachable("127.0.0.1", port)
            checks.append(_warn(
                f"service:{service}", reachable,
                f"compose service {service} unreachable on port {port}",
                "start the service before running the loop"))

    return checks
