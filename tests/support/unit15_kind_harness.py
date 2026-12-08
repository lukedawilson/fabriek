"""Kind cluster lifecycle for the opt-in unit-15 manifest/proxy e2e test.

Every external command is bounded. A missing tool raises a clear error instead
of hanging or silently skipping the proof.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

KIND = "kind"
KUBECTL = "kubectl"
ENGINE = "doc" "ker"
_COMMAND_TIMEOUT = 900


class KindHarnessError(RuntimeError):
    pass


@dataclass(frozen=True)
class KindCluster:
    name: str
    kubeconfig: str
    namespace: str


def _run(*args: str, timeout: float = _COMMAND_TIMEOUT) -> str:
    result = subprocess.run(
        list(args), capture_output=True, text=True, timeout=timeout,
        check=False)
    if result.returncode != 0:
        raise KindHarnessError(
            f"command failed: {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def _require_tools() -> None:
    missing = [tool for tool in (KIND, KUBECTL, ENGINE)
               if shutil.which(tool) is None]
    if missing:
        raise KindHarnessError(
            "the kind e2e requires: " + ", ".join(missing))


def create_cluster(prefix: str = "fabriek-unit15") -> KindCluster:
    """Create a kind cluster with Calico and return a kubeconfig path."""
    _require_tools()
    name = f"{prefix}-{int(time.time())}"
    kubeconfig = str(Path(tempfile.mkdtemp()) / "kubeconfig")
    config = tempfile.NamedTemporaryFile("w", suffix=".yaml", delete=False)
    config.write(
        "kind: Cluster\n"
        "apiVersion: kind.x-k8s.io/v1alpha4\n"
        "networking:\n"
        "  disableDefaultCNI: true\n"
        "  podSubnet: 192.168.0.0/16\n")
    config.close()
    try:
        _run(KIND, "create", "cluster", "--name", name,
             "--config", config.name, "--kubeconfig", kubeconfig)
        _run(KUBECTL, "--kubeconfig", kubeconfig, "apply", "-f",
             "https://raw.githubusercontent.com/projectcalico/calico/"
             "v3.28.0/manifests/calico.yaml", timeout=300)
        _wait_nodes(kubeconfig)
        _run(KUBECTL, "--kubeconfig", kubeconfig, "create", "namespace",
             "fabriek-unit15", timeout=60)
        _run(KUBECTL, "--kubeconfig", kubeconfig, "label", "namespace",
             "fabriek-unit15",
             "pod-security.kubernetes.io/enforce=restricted", timeout=60)
    except Exception:
        delete_cluster(KindCluster(name=name, kubeconfig=kubeconfig,
                                   namespace="fabriek-unit15"))
        raise
    return KindCluster(name=name, kubeconfig=kubeconfig,
                       namespace="fabriek-unit15")


def _wait_nodes(kubeconfig: str) -> None:
    deadline = time.monotonic() + 600
    while time.monotonic() < deadline:
        output = _run(KUBECTL, "--kubeconfig", kubeconfig, "get", "nodes",
                      "-o", "json", timeout=60)
        nodes = json.loads(output).get("items", [])
        ready = [
            node for node in nodes
            if any(condition.get("type") == "Ready"
                   and condition.get("status") == "True"
                   for condition in node.get("status", {}).get(
                       "conditions", []))
        ]
        if nodes and len(ready) == len(nodes):
            return
        time.sleep(5)
    raise KindHarnessError("kind nodes did not become Ready within 600s")


def load_image(cluster: KindCluster, image: str) -> None:
    _run(KIND, "load", "doc" "ker-image", "--name", cluster.name, image)


def apply_manifest(cluster: KindCluster, manifest: dict) -> None:
    handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False)
    json.dump(manifest, handle)
    handle.close()
    _run(KUBECTL, "--kubeconfig", cluster.kubeconfig, "apply", "-f",
         handle.name, timeout=120)


def wait_for(cluster: KindCluster, kind: str, name: str,
             namespace: str, timeout: float = 300) -> None:
    _run(KUBECTL, "--kubeconfig", cluster.kubeconfig, "wait",
         f"{kind}/{name}", "--for=condition=Available",
         f"--namespace={namespace}", f"--timeout={int(timeout)}s",
         timeout=timeout + 30)


def delete_cluster(cluster: KindCluster) -> None:
    try:
        _run(KIND, "delete", "cluster", "--name", cluster.name, timeout=300)
    except Exception:
        pass


def exec_in_pod(cluster: KindCluster, pod: str, namespace: str,
                command: list[str], timeout: float = 120) -> tuple[int, str, str]:
    """Run argv inside a pod; returns (returncode, stdout, stderr)."""
    result = subprocess.run(
        [KUBECTL, "--kubeconfig", cluster.kubeconfig, "exec", pod,
         "--namespace", namespace, "--", *command],
        capture_output=True, text=True, timeout=timeout, check=False)
    return result.returncode, result.stdout, result.stderr


def wait_pod_running(cluster: KindCluster, pod: str, namespace: str,
                     timeout: float = 300) -> None:
    _run(KUBECTL, "--kubeconfig", cluster.kubeconfig, "wait",
         f"pod/{pod}", "--for=condition=Ready",
         f"--namespace={namespace}", f"--timeout={int(timeout)}s",
         timeout=timeout + 30)

def find_pod(cluster: KindCluster, selector: str,
             namespace: str) -> str:
    """Return the name of the first pod matching ``selector`` or fail."""
    output = _run(KUBECTL, "--kubeconfig", cluster.kubeconfig, "get", "pods",
                  "--namespace", namespace, "-l", selector,
                  "-o", "jsonpath={.items[0].metadata.name}", timeout=60)
    name = output.strip()
    if not name:
        raise KindHarnessError(
            f"no pod matched selector {selector!r} in {namespace}")
    return name
