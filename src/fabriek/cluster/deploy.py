"""Deploy the control-plane manifests (unit 6, ID-10).

Plain versioned YAML, no templating engine: the files are read, validated
against the fixed safety rules (no LoadBalancer, no Ingress, digest-pinned
images, PSA restricted namespaces), and applied with the official client.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any, Iterable

import yaml

MANIFESTS_DIR = Path(__file__).with_name("manifests")
TEMPLATES_DIR = MANIFESTS_DIR / "templates"
FORBIDDEN_KINDS = {"Ingress"}
FORBIDDEN_SERVICE_TYPES = {"LoadBalancer", "NodePort"}
ENGINE_IMAGE_PLACEHOLDER = "__ENGINE_IMAGE__"


class ManifestError(RuntimeError):
    """A manifest violates a fixed deployment rule."""


def manifest_files(directory: str | Path | None = None) -> list[Path]:
    base = Path(directory) if directory else MANIFESTS_DIR
    return sorted(path for path in base.glob("*.yaml") if path.is_file())


def load_manifests(directory: str | Path | None = None, *,
                   engine_image: str | None = None) -> list[dict[str, Any]]:
    documents: list[dict[str, Any]] = []
    for path in manifest_files(directory):
        loaded = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
        documents.extend(doc for doc in loaded if doc)
    _substitute_engine_image(documents, engine_image)
    return documents


def _substitute_engine_image(documents: Iterable[dict[str, Any]],
                             engine_image: str | None) -> None:
    for doc in documents:
        for container in _containers(doc):
            if container.get("image") != ENGINE_IMAGE_PLACEHOLDER:
                continue
            if not engine_image:
                raise ManifestError(
                    "the control-plane manifests need an engine image: pass "
                    "--engine-image (the ACR-imported digest, or a local tag "
                    "such as fabriek-engine:test for a kind cluster)")
            container["image"] = engine_image


def validate_manifests(documents: Iterable[dict[str, Any]],
                       allowed_unpinned: Iterable[str] = ()) -> None:
    allowed = set(allowed_unpinned)
    for doc in documents:
        kind = doc.get("kind")
        name = str((doc.get("metadata") or {}).get("name", "<unnamed>"))
        if kind in FORBIDDEN_KINDS:
            raise ManifestError(
                f"{kind} {name} is forbidden: the control plane is internal")
        if kind == "Service":
            service_type = (doc.get("spec") or {}).get("type", "ClusterIP")
            if service_type in FORBIDDEN_SERVICE_TYPES:
                raise ManifestError(
                    f"Service {name} must stay ClusterIP, got {service_type}")
        if kind == "Namespace":
            labels = (doc.get("metadata") or {}).get("labels") or {}
            if labels.get("fabriek.io/run-id") is not None:
                if labels.get("pod-security.kubernetes.io/enforce") != "restricted":
                    raise ManifestError(
                        f"sandbox namespace {name} must enforce PSA restricted")
        if kind in {"Deployment", "Pod", "CronJob"}:
            _validate_images(doc, name, allowed)


def _validate_images(doc: dict[str, Any], name: str,
                     allowed_unpinned: set[str]) -> None:
    for container in _containers(doc):
        image = str(container.get("image") or "")
        if image in allowed_unpinned:
            continue
        if "@sha256:" not in image:
            raise ManifestError(
                f"{doc.get('kind')} {name} container image is not "
                f"digest-pinned: {image!r}")


def _containers(doc: dict[str, Any]) -> list[dict[str, Any]]:
    spec = doc.get("spec") or {}
    if doc.get("kind") == "CronJob":
        spec = ((spec.get("jobTemplate") or {}).get("spec") or {})
    if doc.get("kind") == "Pod":
        return list(spec.get("containers") or [])
    template = (spec.get("template") or {}).get("spec") or {}
    containers = list(template.get("containers") or [])
    containers.extend(template.get("initContainers") or [])
    return containers


def apply_manifests(documents: Iterable[dict[str, Any]],
                    *, kubeconfig: dict[str, Any] | None = None,
                    allowed_unpinned: Iterable[str] = ()) -> int:
    """Apply every document. Import of the client is lazy (cloud extra)."""
    docs = list(documents)
    validate_manifests(docs, allowed_unpinned=allowed_unpinned)
    try:
        from kubernetes import client as k8s_client
        from kubernetes import config as k8s_config
        from kubernetes import utils as k8s_utils
    except ImportError as exc:
        raise ManifestError(
            "the kubernetes client is not installed - install fabriek with "
            "the [cloud] extra") from exc
    if kubeconfig is not None:
        k8s_config.load_kube_config_from_dict(kubeconfig)
    else:
        k8s_config.load_kube_config()
    api = k8s_client.ApiClient()
    for doc in docs:
        k8s_utils.create_from_dict(api, doc, verbose=False)
    return len(docs)


def run_cluster_apply(argv: list[str]) -> int:
    parser = _apply_parser()
    args = parser.parse_args(argv)
    allowed = {args.engine_image} if args.engine_image else set()
    try:
        documents = load_manifests(args.manifests,
                                   engine_image=args.engine_image)
        validate_manifests(documents, allowed_unpinned=allowed)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    if args.dry_run:
        print(yaml.safe_dump_all(documents, sort_keys=False))
        return 0
    try:
        count = apply_manifests(documents, allowed_unpinned=allowed)
    except ManifestError as exc:
        print(f"fabriek: {exc}", file=__import__("sys").stderr)
        return 1
    print(f"applied {count} manifest(s)")
    return 0


def _apply_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fabriek cluster apply",
        description="Deploy the control-plane manifests to the current cluster.")
    parser.add_argument("--manifests", type=Path, default=None,
                        help="manifest directory (default: the bundled set)")
    parser.add_argument("--engine-image", default=None,
                        help="control-plane image reference injected into the "
                             "manifests (required: the bundled set ships a "
                             "placeholder; use the ACR-imported digest, or a "
                             "local tag for a kind cluster)")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the manifests after validating them")
    return parser
