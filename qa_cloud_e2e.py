#!/usr/bin/env python3
"""L2 cloud end-to-end driver for the cluster trust boundary.

This is deliberately separate from qa-e2e.sh. qa-e2e is the local Docker,
mechanical pipeline demo. This driver prepares two disposable private GitHub
repos, applies the control plane to AKS, submits one real LLM agent step per
repo, and verifies the terminal run state and pushed branch.

The cloud pieces are operator-run. The dry-run and generated artifacts are
covered by tests so the driver can be reviewed without an AKS account.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

ROOT = Path(__file__).resolve().parent
DEFAULT_OWNER = "lukedawilson"
DEFAULT_TENANT = "cloud-e2e"
DEFAULT_TENANT_SECRET = "tenant-cloud-e2e"
DEFAULT_REPO_PREFIX = "fabriek-cloud-e2e"
DEFAULT_CLUSTER = "fabriek-probe"
DEFAULT_RESOURCE_GROUP = "fabriek-probe-rg"
DEFAULT_ACR = "fabriekprobeacr"
DEFAULT_STORAGE_CLASS = "managed-csi"
DEFAULT_ACCESS_MODE = "ReadWriteOnce"
DEFAULT_API_PORT = 18080
DEFAULT_TIMEOUT = 1200
LLM_RESULT = "fabriek-cloud-e2e-ok"
TERMINAL_STATES = {"COMPLETED", "FAILED", "CANCELLED"}


class CloudE2EError(RuntimeError):
    """A cloud setup or verification failure."""


def _run(
    command: Sequence[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
    capture: bool = True,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            list(command), cwd=str(cwd) if cwd else None, env=env,
            input=stdin, text=True, capture_output=capture, check=False)
    except FileNotFoundError as exc:
        raise CloudE2EError(
            f"command not found: {command[0]}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise CloudE2EError(
            f"command failed ({result.returncode}): {' '.join(command)}"
            + (f": {detail}" if detail else ""))
    return result


def _out(result: subprocess.CompletedProcess[str]) -> str:
    return (result.stdout or "").strip()


def _safe_text(value: str) -> str:
    """Keep generated secret values out of diagnostics."""
    return value


def render_pipeline() -> str:
    """A small cluster-only pipeline with one real LLM agent stage."""
    return f"""name: qa-cloud-e2e
max_attempts: 1
deps_policy: open
isolation:
  cpus: 0.5
  memory: 1g
llm:
  model: openai/deepseek-flash
  base_url: https://api.deepseek.com
  api_key_secret: {{from: kubernetes, key: tenant/OPENAI_API_KEY}}
  reasoning_effort: medium
agents_dir: ../agents
steps:
  - name: llm
    agent: llm_smoke
    reasoning_effort: medium
    max_iterations: 3
    mounts: [{{path: ".", mode: rw}}]
    on_pass: verify
  - name: verify
    command: >-
      python -c "import pathlib; p=pathlib.Path('llm-result.txt'); text=p.read_text().strip(); assert text == '{LLM_RESULT}', text"
    mounts: [{{path: ".", mode: ro}}]
    on_pass: success
"""


def render_agent() -> str:
    return f"""---
name: llm_smoke
tools: [terminal]
---
# LLM smoke

This is the L2 cloud smoke test. Use the terminal tool once to write a file,
then finish with one sentence.

Run exactly this command:

```bash
python -c "from pathlib import Path; Path('llm-result.txt').write_text('{LLM_RESULT}')"
```

Do not change any other file. Do not use the network. Do not run tests. After
the command succeeds, finish with a one-line confirmation.
"""


def render_plan(repo_name: str) -> str:
    return f"""# Cloud E2E plan for {repo_name}

Status: IN PROGRESS

This plan exists to give the real cluster run a document source. The pipeline
has one LLM stage and one command verifier.
"""


def render_repo_files(repo_name: str) -> dict[str, str]:
    return {
        "README.md": f"# {repo_name}\n\nDisposable cloud E2E repository.\n",
        "fabriek/pipeline.yaml": render_pipeline(),
        "agents/llm_smoke.agent.md": render_agent(),
        "planning-docs/demo.md": render_plan(repo_name),
    }


def write_repo_tree(root: Path, *, marker: str, repo_name: str) -> str:
    """Write and commit one disposable repository; return its commit SHA."""
    root = Path(root)
    if root.exists():
        if any(root.iterdir()):
            raise CloudE2EError(f"repository directory is not empty: {root}")
    else:
        root.mkdir(parents=True)
    for relative, content in render_repo_files(repo_name).items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content.replace("{marker}", marker), encoding="utf-8")
    _run(["git", "init", "-q"], cwd=root)
    _run(["git", "config", "user.name", "qa-cloud-e2e"], cwd=root)
    _run(["git", "config", "user.email", "qa-cloud-e2e@example.invalid"],
         cwd=root)
    _run(["git", "add", "-A"], cwd=root)
    _run(["git", "commit", "-q", "-m", "Initial cloud E2E repository"],
         cwd=root)
    return _out(_run(["git", "rev-parse", "HEAD"], cwd=root))


def _repo_url(owner: str, repo: str) -> str:
    return f"https://github.com/{owner}/{repo}.git"


def build_apply_command(
    *,
    engine_image: str,
    storage_class: str,
    access_mode: str,
    tenant: str,
    tenant_secret: str,
    profile_file: Path,
    python: str | None = None,
) -> list[str]:
    python = python or sys.executable
    return [
        python, "-m", "fabriek", "cluster", "apply",
        "--engine-image", engine_image,
        "--run-data-storage-class", storage_class,
        "--run-data-access-mode", access_mode,
        "--tenant-secret", f"{tenant}={tenant_secret}",
        "--egress-profile-file", str(profile_file),
    ]


def build_submit_command(
    *,
    api_url: str,
    repo_url: str,
    repo_root: Path,
    tenant: str,
    owner: str,
    git_token_ref: str,
    python: str | None = None,
    plan: str = "planning-docs/demo.md",
    base_ref: str = "main",
) -> list[str]:
    python = python or sys.executable
    pipeline = Path(repo_root) / "fabriek" / "pipeline.yaml"
    return [
        python, "-m", "fabriek", str(pipeline),
        "--plan", plan,
        "--cluster",
        "--api-url", api_url,
        "--tenant", tenant,
        "--owner", owner,
        "--repo-url", repo_url,
        "--base-ref", base_ref,
        "--git-token-ref", git_token_ref,
        "--git-author-name", "qa-cloud-e2e",
        "--git-author-email", "qa-cloud-e2e@example.invalid",
    ]


@dataclass(frozen=True)
class TokenMaterial:
    viewer_token: str
    worker_token: str
    retention_token: str
    viewer_map: str
    system_map: str

    @classmethod
    def create(cls, tenant: str, owner: str) -> "TokenMaterial":
        viewer = secrets.token_urlsafe(32)
        worker = secrets.token_urlsafe(32)
        retention = secrets.token_urlsafe(32)
        viewer_map = json.dumps(
            {viewer: {"tenant_id": tenant, "owner_id": owner,
                      "role": "viewer", "scope": "tenant"}},
            separators=(",", ":"), sort_keys=True)
        system_map = json.dumps(
            {worker: {"tenant_id": tenant, "role": "worker",
                      "scope": "tenant"},
             retention: {"tenant_id": tenant, "role": "retention",
                         "scope": "tenant"}},
            separators=(",", ":"), sort_keys=True)
        return cls(viewer, worker, retention, viewer_map, system_map)


def decode_token_map(raw: str) -> dict[str, dict[str, Any]]:
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise CloudE2EError("token map is not a JSON object")
    return parsed


def secret_manifest(
    name: str,
    namespace: str,
    values: dict[str, str],
    *,
    labels: dict[str, str] | None = None,
) -> dict[str, Any]:
    metadata: dict[str, Any] = {"name": name, "namespace": namespace}
    if labels:
        metadata["labels"] = dict(labels)
    return {
        "apiVersion": "v1",
        "kind": "Secret",
        "metadata": metadata,
        "type": "Opaque",
        "data": {
            key: base64.b64encode(value.encode("utf-8")).decode("ascii")
            for key, value in sorted(values.items())
        },
    }


def _kubectl(
    kubeconfig: Path,
    context: str,
    args: Sequence[str],
    *,
    stdin: str | None = None,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    return _run(
        ["kubectl", "--kubeconfig", str(kubeconfig), "--context", context,
         *args],
        stdin=stdin, check=check)


def _apply_json(kubeconfig: Path, context: str,
                document: dict[str, Any]) -> None:
    _kubectl(kubeconfig, context, ["apply", "-f", "-"],
             stdin=json.dumps(document))


def _resolve_public(host: str) -> str:
    """Resolve an AKS API FQDN through a public resolver.

    The host resolver on this workstation has returned stale NXDOMAIN for a
    restarted AKS API. Public DNS has been authoritative; use it for the
    temporary kubeconfig only.
    """
    candidates = [
        ["dig", "+short", host, "@8.8.8.8"],
        ["dig", "+short", host, "@1.1.1.1"],
        ["nslookup", host, "8.8.8.8"],
    ]
    for command in candidates:
        try:
            result = _run(command, check=False)
        except CloudE2EError:
            continue
        for line in _out(result).splitlines():
            value = line.strip()
            if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", value):
                return value
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        raise CloudE2EError(
            f"cannot resolve the AKS API host {host!r}: {exc}") from exc
    addresses = sorted({item[4][0] for item in infos})
    if not addresses:
        raise CloudE2EError(f"no address for the AKS API host {host!r}")
    return addresses[0]


def _aks_fqdn(cluster: str, resource_group: str) -> str:
    result = _run([
        "az", "aks", "show", "-g", resource_group, "-n", cluster,
        "--query", "fqdn", "-o", "tsv"])
    fqdn = _out(result)
    if not fqdn:
        raise CloudE2EError("AKS returned no API FQDN")
    return fqdn


def _prepare_kubeconfig(
    *,
    cluster: str,
    resource_group: str,
    context: str,
    path: Path,
) -> Path:
    """Get AKS credentials and make a DNS-robust temporary kubeconfig."""
    _run([
        "az", "aks", "get-credentials", "-g", resource_group, "-n", cluster,
        "--context", context, "--overwrite-existing"])
    direct = _run(
        ["kubectl", "--context", context, "get", "ns"], check=False)
    if direct.returncode == 0:
        _run(["kubectl", "config", "view", "--raw", "-o", "json"])
        source = os.environ.get("KUBECONFIG", str(Path.home() / ".kube/config"))
        config_path = Path(source).expanduser()
        path.write_bytes(config_path.read_bytes())
        return path

    fqdn = _aks_fqdn(cluster, resource_group)
    address = _resolve_public(fqdn)
    raw = _out(_run(["kubectl", "--context", context, "config", "view",
                     "--raw", "-o", "json"]))
    data = json.loads(raw)
    wanted = data.get("current-context") or context
    cluster_name = None
    for entry in data.get("contexts") or []:
        if entry.get("name") == wanted:
            cluster_name = (entry.get("context") or {}).get("cluster")
            break
    if not cluster_name:
        raise CloudE2EError(f"context {wanted!r} has no cluster entry")
    found = False
    for entry in data.get("clusters") or []:
        if entry.get("name") == cluster_name:
            cluster_data = entry.setdefault("cluster", {})
            cluster_data["server"] = f"https://{address}:443"
            cluster_data["tls-server-name"] = fqdn
            found = True
            break
    if not found:
        raise CloudE2EError(f"cluster {cluster_name!r} is missing")
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _ensure_cluster_running(cluster: str, resource_group: str) -> None:
    state = _out(_run([
        "az", "aks", "show", "-g", resource_group, "-n", cluster,
        "--query", "powerState.code", "-o", "tsv"], check=False))
    if state == "Running":
        return
    _run(["az", "aks", "start", "-g", resource_group, "-n", cluster,
          "--no-wait"])
    deadline = time.monotonic() + 900
    while time.monotonic() < deadline:
        state = _out(_run([
            "az", "aks", "show", "-g", resource_group, "-n", cluster,
            "--query", "powerState.code", "-o", "tsv"], check=False))
        if state == "Running":
            return
        time.sleep(10)
    raise CloudE2EError(f"AKS {cluster} did not start within 15 minutes")


def _ensure_acr_attached(
    *, cluster: str, resource_group: str, acr: str, kubeconfig: Path
) -> None:
    result = _run([
        "az", "aks", "check-acr", "-g", resource_group, "-n", cluster,
        "--acr", f"{acr}.azurecr.io"], check=False)
    if result.returncode == 0:
        return
    _run([
        "az", "aks", "update", "-g", resource_group, "-n", cluster,
        "--attach-acr", acr])


def _build_image(acr: str, repo_root: Path) -> str:
    tag = f"{acr}.azurecr.io/fabriek-engine:cloud-e2e-{int(time.time())}"
    _run(["docker", "build", "--platform", "linux/amd64",
          "-f", "Dockerfile.engine", "-t", tag, "."], cwd=repo_root)
    _run(["az", "acr", "login", "--name", acr])
    _run(["docker", "push", tag])
    digest = _out(_run([
        "docker", "inspect", "--format", "{{index .RepoDigests 0}}", tag]))
    if "@sha256:" not in digest:
        raise CloudE2EError(f"could not resolve a digest for {tag}")
    return digest


def _ensure_repo(
    *, owner: str, repo: str, root: Path, repo_name: str
) -> str:
    full = f"{owner}/{repo}"
    view = _run(["gh", "repo", "view", full, "--json", "visibility"],
                check=False)
    if view.returncode != 0:
        _run(["gh", "repo", "create", full, "--private",
              "--description", "Disposable fabriek cloud e2e repository"])
    else:
        data = json.loads(_out(view))
        if data.get("visibility") != "PRIVATE":
            raise CloudE2EError(f"{full} exists and is not private")
    sha = write_repo_tree(root, marker=repo, repo_name=repo_name)
    _run(["git", "remote", "add", "origin", _repo_url(owner, repo)], cwd=root,
         check=False)
    _run(["git", "branch", "-M", "main"], cwd=root)
    _run(["git", "push", "--force", "-u", "origin", "main"], cwd=root)
    return sha


def _api_request(
    url: str, token: str, path: str = "/runs"
) -> dict[str, Any]:
    request = urllib.request.Request(
        url.rstrip("/") + path,
        headers={"Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise CloudE2EError(
            f"API {path} failed with {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise CloudE2EError(f"API {path} is unreachable: {exc}") from exc


def _poll_run(
    api_url: str, token: str, run_id: str, *, timeout: float
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        payload = _api_request(api_url, token, f"/runs/{run_id}")
        run = payload.get("run") or {}
        if run.get("state") in TERMINAL_STATES:
            return run
        time.sleep(5)
    raise CloudE2EError(f"run {run_id} did not finish within {timeout:.0f}s")


def _verify_branch(repo_root: Path, branch: str) -> None:
    _run(["git", "fetch", "origin", branch], cwd=repo_root)
    text = _out(_run(
        ["git", "show", f"origin/{branch}:llm-result.txt"], cwd=repo_root))
    if text != LLM_RESULT:
        raise CloudE2EError(
            f"pushed artifact mismatch: expected {LLM_RESULT!r}, got {text!r}")


def _prepare_workdir(path: Path) -> None:
    if path.exists():
        if any(path.iterdir()):
            raise CloudE2EError(f"workdir is not empty: {path}")
    else:
        path.mkdir(parents=True)


def _print_command(command: Sequence[str]) -> None:
    print("$ " + " ".join(command))


def _token_secrets(tokens: TokenMaterial, tenant: str) -> list[dict[str, Any]]:
    return [
        secret_manifest("fabriek-viewer-tokens", "fabriek-system",
                        {"tokens": tokens.viewer_map}),
        secret_manifest("fabriek-system-tokens", "fabriek-system",
                        {"tokens": tokens.system_map}),
        secret_manifest("fabriek-worker-token", "fabriek-system",
                        {"token": tokens.worker_token}),
        secret_manifest("fabriek-retention-token", "fabriek-system",
                        {"token": tokens.retention_token}),
    ]


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="L2 fabriek cloud e2e: AKS, real git, one real LLM stage")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--workdir", type=Path, default=None)
    parser.add_argument("--keep", action="store_true",
                        help="keep the local workdir")
    parser.add_argument("--keep-cluster", action="store_true",
                        help="do not stop AKS after the run")
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument("--tenant", default=DEFAULT_TENANT)
    parser.add_argument("--tenant-secret", default=DEFAULT_TENANT_SECRET)
    parser.add_argument("--repo-prefix", default=DEFAULT_REPO_PREFIX)
    parser.add_argument("--cluster", default=DEFAULT_CLUSTER)
    parser.add_argument("--resource-group", default=DEFAULT_RESOURCE_GROUP)
    parser.add_argument("--acr", default=DEFAULT_ACR)
    parser.add_argument("--storage-class", default=DEFAULT_STORAGE_CLASS)
    parser.add_argument("--access-mode", default=DEFAULT_ACCESS_MODE)
    parser.add_argument("--engine-image", default=None)
    parser.add_argument("--api-port", type=int, default=DEFAULT_API_PORT)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--skip-preflight", action="store_true")
    parser.add_argument("--skip-acr-attach", action="store_true")
    parser.add_argument("--no-build", action="store_true")
    return parser.parse_args(argv)


def _dry_run(args: argparse.Namespace) -> int:
    work = args.workdir or Path(tempfile.mkdtemp(prefix="fabriek-cloud-e2e."))
    _prepare_workdir(work)
    for suffix in ("alpha", "beta"):
        repo_name = f"{args.repo_prefix}-{suffix}"
        sha = write_repo_tree(work / suffix, marker=suffix,
                              repo_name=repo_name)
        print(f"repo {repo_name}: {sha}")
    image = args.engine_image or "<built-and-pushed-engine-digest>"
    _print_command(build_apply_command(
        engine_image=image, storage_class=args.storage_class,
        access_mode=args.access_mode, tenant=args.tenant,
        tenant_secret=args.tenant_secret,
        profile_file=ROOT / "fabriek/egress-profiles.yaml"))
    for suffix in ("alpha", "beta"):
        repo_name = f"{args.repo_prefix}-{suffix}"
        _print_command(build_submit_command(
            api_url=f"http://127.0.0.1:{args.api_port}",
            repo_url=_repo_url(args.owner, repo_name),
            repo_root=work / suffix, tenant=args.tenant,
            owner=args.owner, git_token_ref="tenant/GIT_PAT"))
    print("dry-run: no AKS, ACR, GitHub, or LLM request was made")
    return 0


def _preflight(args: argparse.Namespace) -> None:
    missing = [name for name in ("OPENAI_API_KEY",
                                 "GITHUB_PERSONAL_ACCESS_TOKEN")
               if not os.environ.get(name)]
    if missing:
        raise CloudE2EError("missing required environment: "
                            + ", ".join(missing))
    for command in ("az", "gh", "kubectl", "docker", "git"):
        if shutil.which(command) is None:
            raise CloudE2EError(f"required command not found: {command}")
    _run(["gh", "auth", "setup-git"])
    if not args.engine_image and args.no_build:
        raise CloudE2EError("--no-build requires --engine-image")


def _run_cloud(args: argparse.Namespace, work: Path) -> int:
    _preflight(args)
    token_material = TokenMaterial.create(args.tenant, args.owner)
    tenant_secret = args.tenant_secret
    repos: dict[str, Path] = {}
    run_ids: dict[str, str] = {}
    branches: dict[str, str] = {}

    _ensure_cluster_running(args.cluster, args.resource_group)
    kubeconfig = _prepare_kubeconfig(
        cluster=args.cluster, resource_group=args.resource_group,
        context=args.cluster, path=work / "kubeconfig")
    if not args.skip_acr_attach:
        _ensure_acr_attached(
            cluster=args.cluster, resource_group=args.resource_group,
            acr=args.acr, kubeconfig=kubeconfig)
    image = args.engine_image or _build_image(args.acr, ROOT)
    if "@sha256:" not in image:
        raise CloudE2EError("engine image must be digest-pinned")

    for suffix in ("alpha", "beta"):
        repo_name = f"{args.repo_prefix}-{suffix}"
        repo_path = work / suffix
        _ensure_repo(owner=args.owner, repo=repo_name, root=repo_path,
                     repo_name=repo_name)
        repos[suffix] = repo_path

    # Control-plane namespace and token material must exist before apply.
    _kubectl(kubeconfig, args.cluster, [
        "apply", "-f", "-"], stdin=json.dumps({
            "apiVersion": "v1", "kind": "Namespace",
            "metadata": {"name": "fabriek-system"}}))
    for document in _token_secrets(token_material, args.tenant):
        _apply_json(kubeconfig, args.cluster, document)
    # The real key and git PAT are written only through stdin, never argv.
    _apply_json(
        kubeconfig, args.cluster,
        secret_manifest(
            args.tenant_secret, "fabriek-system",
            {"OPENAI_API_KEY": os.environ["OPENAI_API_KEY"],
             "GIT_PAT": os.environ["GITHUB_PERSONAL_ACCESS_TOKEN"]},
            labels={"fabriek.io/tenant-id": args.tenant}))

    apply_command = build_apply_command(
        engine_image=image, storage_class=args.storage_class,
        access_mode=args.access_mode, tenant=args.tenant,
        tenant_secret=tenant_secret,
        profile_file=ROOT / "fabriek/egress-profiles.yaml")
    _print_command(apply_command)
    env = dict(os.environ)
    env["KUBECONFIG"] = str(kubeconfig)
    env["PYTHONPATH"] = str(ROOT / "src")
    # The driver may be run from a loop worktree. Force the fanout dispatcher
    # so --cluster is parsed rather than the in-place single-run parser.
    env["FABRIEK_FANOUT_PARENT_TOKEN"] = "qa-cloud-e2e"
    env.pop("FABRIEK_FANOUT_TOKEN", None)
    env.pop("FABRIEK_FANOUT_RUNS", None)
    _run(apply_command, env=env)
    _restart_control_plane(kubeconfig, args.cluster)

    # Port-forward the ClusterIP API for the submission CLI.
    forward = subprocess.Popen([
        "kubectl", "--kubeconfig", str(kubeconfig), "--context", args.cluster,
        "-n", "fabriek-system", "port-forward",
        "svc/fabriek-submission-api", f"{args.api_port}:8080"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        _wait_port(args.api_port)
        api_url = f"http://127.0.0.1:{args.api_port}"
        for suffix, repo_path in repos.items():
            repo_name = f"{args.repo_prefix}-{suffix}"
            command = build_submit_command(
                api_url=api_url, repo_url=_repo_url(args.owner, repo_name),
                repo_root=repo_path, tenant=args.tenant, owner=args.owner,
                git_token_ref="tenant/GIT_PAT")
            _print_command(command)
            env["FABRIEK_API_TOKEN"] = token_material.viewer_token
            result = _run(command, env=env, cwd=repo_path)
            match = re.search(r"submitted ([0-9a-f]{32})", result.stdout)
            if not match:
                raise CloudE2EError(
                    f"submission did not print a run id: {result.stdout!r}")
            run_ids[suffix] = match.group(1)
        for suffix, run_id in run_ids.items():
            run = _poll_run(api_url, token_material.viewer_token, run_id,
                            timeout=args.timeout)
            if run.get("state") != "COMPLETED":
                raise CloudE2EError(
                    f"{suffix} run {run_id} ended {run.get('state')}")
            branches[suffix] = str(run.get("branch") or "")
            if not branches[suffix]:
                raise CloudE2EError(f"{suffix} run has no branch")
            _verify_branch(repos[suffix], branches[suffix])
            print(f"{suffix}: {run_id} COMPLETED, branch "
                  f"{branches[suffix]} verified")
        return 0
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=10)
        except subprocess.TimeoutExpired:
            forward.kill()
        if not args.keep_cluster:
            _run(["az", "aks", "stop", "-g", args.resource_group,
                  "-n", args.cluster, "--no-wait"], check=False)


def _restart_control_plane(
    kubeconfig: Path, context: str
) -> None:
    """Restart consumers after rotating the token-map Secrets.

    Secret changes do not roll env-based Deployments by themselves. The API and
    workers read their token maps at startup, so a new run must restart both.
    """
    deployments = ("fabriek-submission-api", "fabriek-workers", "fabriek-viz")
    for deployment in deployments:
        _kubectl(kubeconfig, context, [
            "-n", "fabriek-system", "rollout", "restart",
            f"deployment/{deployment}"])
    for deployment in deployments:
        _kubectl(kubeconfig, context, [
            "-n", "fabriek-system", "rollout", "status",
            f"deployment/{deployment}", "--timeout=180s"])


def _wait_port(port: int, *, timeout: float = 60) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            time.sleep(0.5)
    raise CloudE2EError(f"port-forward did not bind 127.0.0.1:{port}")


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(list(argv or sys.argv[1:]))
    if args.dry_run:
        try:
            return _dry_run(args)
        except CloudE2EError as exc:
            print(f"qa-cloud-e2e: {exc}", file=sys.stderr)
            return 2
    work = args.workdir or Path(tempfile.mkdtemp(prefix="fabriek-cloud-e2e."))
    try:
        _prepare_workdir(work)
    except CloudE2EError as exc:
        print(f"qa-cloud-e2e: {exc}", file=sys.stderr)
        return 2
    try:
        return _run_cloud(args, work)
    except CloudE2EError as exc:
        print(f"qa-cloud-e2e: {exc}", file=sys.stderr)
        return 1
    finally:
        if not args.keep:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
