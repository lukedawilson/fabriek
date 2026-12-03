"""Submit fanout entries as independent cluster runs (unit 6, FR-6.9).

The fanout driver stays in the local CLI: it collects the same entries and
applies the same elastic cap, then submits one run per entry instead of
creating local worktrees. Completion comes from the run store, not a child
process token.

The submission carries everything a worker needs to reproduce the local
pipeline without reloading the consumer's environment: the serialised step
graph, the resolved secret locators, the document inputs, and the git
identity/ref facts.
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


def _secret_specs(cfg: Any) -> dict[str, dict[str, Any]]:
    """Serialise every declared SecretSpec (refs only, never values)."""
    specs: dict[str, dict[str, Any]] = {}
    for ref, spec in cfg.secrets.items():
        entry = {"from": spec.from_, "key": spec.key}
        if spec.json_key is not None:
            entry["json_key"] = spec.json_key
        specs[ref] = entry
    return specs


def serialize_step(step: Any) -> dict[str, Any]:
    """One pipeline step, as the run payload carries it to a worker.

    The payload carries the resolved mount set and egress policy, never the
    raw declaration: the worker must enforce the same strict-by-default
    ``mounts:`` and allowlist semantics local mode does, without reloading the
    consumer pipeline. ``env`` drops ``None`` values (inherit-host has no
    meaning in a pod), and command steps carry their timeout, shell flag, and
    ``on_unverifiable`` route.
    """
    from fabriek.core.config import route_target
    from fabriek.engine.egress_policy import assemble_egress_policy
    from fabriek.engine.mounts import resolve_mount_set
    from fabriek.engine.proc import needs_shell, split_command

    mount_set = resolve_mount_set(step.mounts)
    egress_policy = assemble_egress_policy(step.egress)
    data: dict[str, Any] = {
        "name": step.name,
        "kind": step.kind,
        "artifact": step.artifact,
        "env": {key: value for key, value in (step.env or {}).items()
                if value is not None},
        "setup": step.setup,
        "secrets": list(step.secrets),
        "on_pass": route_target(step.on_pass),
        "on_fail": route_target(step.on_fail),
        "on_unverifiable": route_target(step.on_unverifiable),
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
        data["shell"] = needs_shell(step.command)
        data["argv"] = split_command(step.command) if not data["shell"] else []
    if step.timeout is not None:
        data["timeout"] = step.timeout
    if step.verdicts is not None:
        data["verdicts"] = {"pass": step.verdicts.pass_,
                            "fail": step.verdicts.fail}
        if step.verdicts.unverifiable is not None:
            data["verdicts"]["unverifiable"] = step.verdicts.unverifiable
    return data


def pipeline_overrides(pipeline: Path, *,
                       repo_root: Path | None = None,
                       doc_paths: Iterable[str] = (),
                       aidlc_unit: str | None = None,
                       subject: str | None = None) -> dict[str, Any]:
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
        "secrets": _secret_specs(cfg),
        "doc_paths": [str(path) for path in doc_paths],
        "aidlc_unit": aidlc_unit,
        "subject": subject or cfg.name,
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
                      repo_url: str, git_ref: str, git_sha: str,
                      git_author_name: str, git_author_email: str,
                      tenant_id: str, owner_id: str,
                      git_token_ref: str | None = None,
                      github_token_ref: str | None = None,
                      teams_webhook_ref: str | None = None,
                      pipeline_overrides: dict[str, Any] | None = None,
                      repo_root: Path | None = None
                      ) -> list[Submission]:
    """One submission per entry. The API rejects a bearer token whose
    identity does not match the declared tenant and owner."""
    if not tenant_id:
        raise ValueError("cluster submission requires a tenant id")
    if not owner_id:
        raise ValueError("cluster submission requires an owner id")
    if not git_sha:
        raise ValueError(
            "cluster submission requires a resolved base commit sha; resolve "
            "the base ref before submitting")
    if not git_author_name or not git_author_email:
        raise ValueError(
            "cluster submission requires a git author name and email: pass "
            "--git-author-name/--git-author-email or set "
            "FABRIEK_GIT_AUTHOR_NAME/FABRIEK_GIT_AUTHOR_EMAIL")

    submissions: list[Submission] = []
    for entry in entries:
        entry_overrides = dict(pipeline_overrides or {})
        invocation = list(getattr(entry, "invocation", ()) or ())
        plan_docs = _invocation_values(invocation, "--plan")
        entry_overrides.update({
            "entry": entry.label,
            "slug": entry.slug,
            "invocation": invocation,
            "doc_paths": [_repo_relative(path, repo_root)
                          for path in plan_docs],
            "aidlc_unit": _invocation_value(invocation, "--aidlc-unit"),
            "git_sha": git_sha,
            "git_author_name": git_author_name,
            "git_author_email": git_author_email,
            "git_token_ref": git_token_ref,
            "github_token_ref": github_token_ref,
            "teams_webhook_ref": teams_webhook_ref,
        })
        payload = {
            "repo_url": repo_url,
            "git_ref": git_ref,
            "pipeline_path": str(pipeline),
            "overrides": entry_overrides,
        }
        if tenant_id:
            payload["tenant_id"] = tenant_id
        if owner_id:
            payload["owner_id"] = owner_id
        submissions.append(Submission(slug=entry.slug, label=entry.label,
                                      payload=payload))
    return submissions


def _invocation_value(invocation: list[str], flag: str) -> str | None:
    values = _invocation_values(invocation, flag)
    return values[0] if values else None


def _invocation_values(invocation: list[str], flag: str) -> list[str]:
    return [invocation[index + 1] for index, token in enumerate(invocation)
            if token == flag and index + 1 < len(invocation)]


def _repo_relative(raw: str, repo_root: Path | None) -> str:
    """A plan path as the worker's clone sees it (repo-relative when inside).

    An absolute path outside the repo cannot be re-rooted into the clone, so
    it is refused rather than silently read from the wrong place.
    """
    path = Path(raw)
    if repo_root is None or not path.is_absolute():
        return str(path)
    try:
        return str(path.resolve().relative_to(Path(repo_root).resolve()))
    except ValueError as exc:
        raise ValueError(
            f"plan doc {raw!r} is outside the repo root {repo_root}; cluster "
            "runs resolve document inputs from the worker's clone") from exc


def submit_all(client: ApiClient, submissions: Iterable[Submission]
               ) -> list[dict[str, Any]]:
    return [client.submit(**submission.payload) for submission in submissions]
