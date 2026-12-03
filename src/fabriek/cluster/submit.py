"""Submit fanout entries as independent cluster runs (unit 6, FR-6.9).

The fanout driver stays in the local CLI: it collects the same entries and
applies the same elastic cap, then submits one run per entry instead of
creating local worktrees. Completion comes from the run store, not a child
process token.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from .workers import ApiClient


@dataclass(frozen=True)
class Submission:
    slug: str
    label: str
    payload: dict[str, Any]


def repo_url_from(root: Path) -> str:
    """Read the consumer repo URL from git config (read-only)."""
    result = subprocess.run(
        ["git", "config", "--get", "remote.origin.url"], cwd=root,
        capture_output=True, text=True, check=False)
    url = result.stdout.strip()
    if result.returncode != 0 or not url:
        raise ValueError(
            f"cannot resolve the consumer repo URL from {root}; pass "
            "--repo-url explicitly")
    return url


def serialize_step(step: Any) -> dict[str, Any]:
    """One pipeline step, as the run payload carries it to a worker.

    The payload carries the resolved mount set and egress policy, never the
    raw declaration: the worker must enforce the same strict-by-default
    ``mounts:`` and allowlist semantics local mode does, without reloading the
    consumer pipeline.
    """
    from fabriek.core.config import route_target
    from fabriek.engine.egress_policy import assemble_egress_policy
    from fabriek.engine.mounts import resolve_mount_set
    from fabriek.engine.proc import split_command

    mount_set = resolve_mount_set(step.mounts)
    egress_policy = assemble_egress_policy(step.egress)
    data: dict[str, Any] = {
        "name": step.name,
        "kind": step.kind,
        "artifact": step.artifact,
        "env": {key: value for key, value in (step.env or {}).items()},
        "setup": step.setup,
        "secrets": list(step.secrets),
        "on_pass": route_target(step.on_pass),
        "on_fail": route_target(step.on_fail),
        "retry": bool(getattr(step.on_fail, "retry", False)),
        "action": step.action,
        "mounts": mount_set.to_dict(),
        "egress": {
            "class": egress_policy.policy_class,
            "targets": [target.to_spec() for target in egress_policy.targets],
        },
    }
    if step.command:
        data["command"] = step.command
        data["argv"] = split_command(step.command)
    if step.verdicts is not None:
        data["verdicts"] = {"pass": step.verdicts.pass_,
                            "fail": step.verdicts.fail}
    return data


def pipeline_overrides(pipeline: Path, *,
                       repo_root: Path | None = None) -> dict[str, Any]:
    """Resolve the pipeline's steps and isolation server-side-equivalent.

    The submitting CLI already holds the consumer pipeline, so it serialises
    the run's step graph once; workers then execute the submitted steps instead
    of producing a zero-step false success.
    """
    from fabriek.core.config import load_config

    from fabriek.engine.isolation import (resolve_effective_profile,
                                          resolve_image_ref)

    cfg = load_config(Path(pipeline))
    profile = resolve_effective_profile(cfg.isolation)
    overrides: dict[str, Any] = {
        "steps": [serialize_step(step) for step in cfg.steps],
        "max_attempts": cfg.max_attempts,
        "isolation": {
            "image": resolve_image_ref(profile.image),
            "memory": profile.memory,
            "cpus": profile.cpus,
        },
    }
    if repo_root is not None:
        try:
            overrides["pipeline_relpath"] = str(
                Path(pipeline).resolve().relative_to(Path(repo_root).resolve()))
        except ValueError:
            pass
    return overrides


def build_submissions(entries: Iterable[Any], *, pipeline: Path,
                      repo_url: str, git_ref: str,
                      tenant_id: str | None = None,
                      owner_id: str | None = None,
                      pipeline_overrides: dict[str, Any] | None = None
                      ) -> list[Submission]:
    """One submission per entry. Identity comes from the bearer token; an
    explicit tenant/owner is optional but the API rejects a mismatch."""
    submissions: list[Submission] = []
    for entry in entries:
        overrides: dict[str, Any] = {
            "entry": entry.label,
            "slug": entry.slug,
            "invocation": list(getattr(entry, "invocation", ()) or ()),
        }
        overrides.update(pipeline_overrides or {})
        payload = {
            "repo_url": repo_url,
            "git_ref": git_ref,
            "pipeline_path": str(pipeline),
            "overrides": overrides,
        }
        if tenant_id:
            payload["tenant_id"] = tenant_id
        if owner_id:
            payload["owner_id"] = owner_id
        submissions.append(Submission(slug=entry.slug, label=entry.label,
                                      payload=payload))
    return submissions


def submit_all(client: ApiClient, submissions: Iterable[Submission]
               ) -> list[dict[str, Any]]:
    return [client.submit(**submission.payload) for submission in submissions]
