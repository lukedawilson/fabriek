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
        _validate_secret_spec(f"secret {ref!r}", spec.from_, spec.key)
        entry = {"from": spec.from_, "key": spec.key}
        if spec.json_key is not None:
            entry["json_key"] = spec.json_key
        specs[ref] = entry
    return specs


CLUSTER_SECRET_FROM = "kubernetes"
TENANT_LOCATOR_PREFIX = "tenant/"


def _tenant_locator(key: str, *, label: str) -> str:
    if not key.startswith(TENANT_LOCATOR_PREFIX):
        raise ValueError(
            f"{label} must use the logical 'tenant/<key>' locator; got {key!r}")
    if key == TENANT_LOCATOR_PREFIX:
        raise ValueError(f"{label} has an empty tenant locator key")
    return key


def _validate_secret_spec(label: str, from_: str, key: str) -> None:
    if from_ != CLUSTER_SECRET_FROM:
        raise ValueError(
            f"{label} must use 'from: kubernetes'; a cluster worker has no "
            f"local {from_!r} secret provider")
    _tenant_locator(key, label=label)


def _llm_auth_entry(llm: Any, *, label: str) -> dict[str, Any]:
    """The validation-only credential reference for one LLM config."""
    env = getattr(llm, "api_key_env", None)
    secret = getattr(llm, "api_key_secret", None)
    if env is not None and secret is None:
        raise ValueError(
            f"{label} sets api_key_env but no api_key_secret; cluster "
            "execution cannot read the worker environment - add an "
            "authorized 'api_key_secret' with a tenant/<key> locator")
    entry: dict[str, Any] = {}
    if env is not None:
        entry["api_key_env"] = env
    if secret is not None:
        _validate_secret_spec(label, secret.from_, secret.key)
        entry["api_key_secret"] = {"from": secret.from_, "key": secret.key}
    return entry


def _llm_auth(cfg: Any) -> dict[str, Any]:
    return {
        "default": _llm_auth_entry(cfg.llm, label="llm"),
        "profiles": {
            name: _llm_auth_entry(profile, label=f"llm profile {name!r}")
            for name, profile in (cfg.llms or {}).items()
        },
    }


def verify_pipeline_provenance(pipeline: Path, repo_root: Path,
                               git_sha: str) -> str:
    """Return the repo-relative pipeline path after proving tracked equality.

    Cluster execution loads the pipeline from the submitted commit, so a
    working-tree edit, an untracked file, or an out-of-repo path would let the
    submitter route different bytes than the worker executes.
    """
    if not git_sha:
        raise ValueError("cluster submission requires a resolved git_sha")
    root = Path(repo_root).resolve()
    resolved = Path(pipeline).resolve()
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(
            f"pipeline {pipeline!s} is outside the repo root {root}; cluster "
            "runs execute the committed pipeline from the worker's clone, so "
            "submit an in-repo pipeline") from exc
    relpath = relative.as_posix()
    show = subprocess.run(
        ["git", "-C", str(root), "show", f"{git_sha}:{relpath}"],
        capture_output=True, check=False)
    if show.returncode != 0:
        raise ValueError(
            f"pipeline {relpath!r} is not tracked at {git_sha}; commit the "
            "pipeline before submitting a cluster run")
    if resolved.read_bytes() != show.stdout:
        raise ValueError(
            f"pipeline {relpath!r} differs from the committed file at "
            f"{git_sha}; commit the pipeline before submitting a cluster run")
    return relpath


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
    from fabriek.engine.mounts import resolve_mount_set
    from fabriek.engine.proc import needs_shell, split_command

    mount_set = resolve_mount_set(step.mounts)
    egress_profile = step.egress.profile if step.egress is not None else None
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
        # Version 2 carries a run-scoped profile name only; raw class/targets
        # are never serialized from a cluster submission.
        "egress_profile": egress_profile,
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


def executable_overrides(cfg: Any) -> dict[str, Any]:
    """The executable part of a pipeline, as a run payload carries it.

    The worker rebuilds this same dictionary from the committed clone and
    compares it with the submitted override block before it creates any pod,
    so a direct API caller cannot pair a valid committed pipeline with forged
    commands, routing, verdict vocabulary, mounts, egress, isolation, secret
    declarations, or LLM credentials.
    """
    from fabriek.engine.isolation import (resolve_effective_profile,
                                          resolve_image_ref)

    from fabriek.cluster.run_store import CURRENT_SUBMISSION_VERSION

    profile = resolve_effective_profile(cfg.isolation)
    return {
        "submission_version": CURRENT_SUBMISSION_VERSION,
        "steps": [serialize_step(step) for step in cfg.steps],
        "max_attempts": cfg.max_attempts,
        "secrets": _secret_specs(cfg),
        "llm_auth": _llm_auth(cfg),
        "isolation": {
            "image": resolve_image_ref(profile.image),
            "memory": profile.memory,
            "cpus": profile.cpus,
        },
    }


def pipeline_overrides(pipeline: Path, *,
                       repo_root: Path | None = None,
                       doc_paths: Iterable[str] = (),
                       aidlc_unit: str | None = None,
                       subject: str | None = None,
                       git_sha: str | None = None) -> dict[str, Any]:
    """Resolve the pipeline's steps and isolation server-side-equivalent.

    The submitting CLI already holds the consumer pipeline, so it serialises
    the run's step graph once; workers then execute the submitted steps instead
    of producing a zero-step false success.
    """
    from fabriek.core.config import load_config

    cfg = load_config(Path(pipeline))
    if cfg.companions or any(step.companions for step in cfg.steps):
        raise ValueError(
            "cluster runs do not support companion repositories: companions "
            "are host-directory mounts with environment expansion, which a "
            "worker does not have - remove companions or run locally")
    overrides: dict[str, Any] = executable_overrides(cfg)
    overrides["doc_paths"] = [str(path) for path in doc_paths]
    overrides["aidlc_unit"] = aidlc_unit
    if subject is not None:
        overrides["subject"] = subject
    if repo_root is None:
        raise ValueError(
            "cluster submission requires a repo root so the pipeline path is "
            "proved to live in the submitted repository")
    if git_sha is not None:
        overrides["pipeline_relpath"] = verify_pipeline_provenance(
            Path(pipeline), Path(repo_root), git_sha)
    else:
        root = Path(repo_root).resolve()
        try:
            overrides["pipeline_relpath"] = str(
                Path(pipeline).resolve().relative_to(root).as_posix())
        except ValueError as exc:
            raise ValueError(
                f"pipeline {pipeline!s} is outside the repo root {root}; "
                "cluster runs execute the committed pipeline from the "
                "worker's clone, so submit an in-repo pipeline") from exc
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
        from fabriek.cluster.run_store import CURRENT_SUBMISSION_VERSION

        entry_overrides = dict(pipeline_overrides or {})
        entry_overrides.setdefault("submission_version",
                                   CURRENT_SUBMISSION_VERSION)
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
            "pipeline_path": entry_overrides.get("pipeline_relpath")
            or str(pipeline),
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
