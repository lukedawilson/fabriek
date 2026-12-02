"""GitHub pull-request and comment client (unit 6, FR-6.12).

One PR per branch: the client looks up an existing open or closed PR for the
run branch and appends a comment there; only an absent PR creates a new one.
Transport is the stdlib HTTP client behind an injectable ``opener`` so the
network boundary is the only thing a test replaces.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import quote, urlencode, urlsplit

ApiBase = str
Opener = Callable[[urllib.request.Request], Any]


class GitHubError(RuntimeError):
    """A loud GitHub API failure (auth, scope, or transport)."""


def parse_repo(repo_url: str) -> str:
    """Return ``owner/name`` from an https or ssh GitHub URL."""
    raw = repo_url.strip()
    if raw.endswith(".git"):
        raw = raw[:-4]
    if raw.startswith("git@"):
        _, _, path = raw.partition(":")
        parts = path.strip("/").split("/")
    else:
        parts = urlsplit(raw).path.strip("/").split("/")
    if len(parts) < 2 or not parts[0] or not parts[1]:
        raise GitHubError(f"cannot parse a GitHub repository from {repo_url!r}")
    return f"{parts[-2]}/{parts[-1]}"


def _default_opener(request: urllib.request.Request) -> Any:
    return urllib.request.urlopen(request, timeout=30)


class GitHubClient:
    def __init__(self, token: str, *, api_base: ApiBase = "https://api.github.com",
                 opener: Opener | None = None):
        if not token:
            raise GitHubError("a GitHub token is required for PR reporting")
        self.token = token
        self.api_base = api_base.rstrip("/")
        self._opener = opener or _default_opener

    def _request(self, method: str, path: str,
                 body: dict[str, Any] | None = None) -> Any:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            self.api_base + path, data=data, method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "fabriek",
            })
        try:
            with self._opener(request) as response:
                payload = response.read()
                return json.loads(payload.decode("utf-8")) if payload else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            if exc.code in (401, 403) and "pull" in detail.lower():
                raise GitHubError(
                    "the tenant token lacks pull-request scope: " + detail
                ) from exc
            raise GitHubError(
                f"GitHub {method} {path} failed with {exc.code}: {detail}"
            ) from exc

    def find_pull_request(self, repo: str, branch: str) -> dict[str, Any] | None:
        owner = repo.split("/", 1)[0]
        query = urlencode({"head": f"{owner}:{branch}", "state": "all",
                           "per_page": 1})
        found = self._request("GET", f"/repos/{repo}/pulls?{query}")
        return found[0] if found else None

    def comment_on(self, repo: str, number: int, body: str) -> dict[str, Any]:
        return self._request(
            "POST", f"/repos/{repo}/issues/{number}/comments", {"body": body})

    def create_pull_request(self, repo: str, *, head: str, base: str,
                            title: str, body: str) -> dict[str, Any]:
        return self._request("POST", f"/repos/{repo}/pulls", {
            "head": head, "base": base, "title": title, "body": body})

    def open_or_comment(self, *, repo: str, branch: str, base: str,
                        title: str, body: str) -> dict[str, Any]:
        """Return ``{"action": "comment"|"opened", ...}`` for one branch."""
        existing = self.find_pull_request(repo, branch)
        if existing is not None:
            comment = self.comment_on(repo, int(existing["number"]), body)
            return {"action": "comment", "number": existing["number"],
                    "url": comment.get("html_url"), "pr_url": existing.get(
                        "html_url")}
        created = self.create_pull_request(
            repo, head=branch, base=base, title=title, body=body)
        return {"action": "opened", "number": created["number"],
                "url": created.get("html_url"),
                "pr_url": created.get("html_url")}


def post_report(*, client: GitHubClient, repo_url: str, branch: str,
                base: str, title: str, body: str) -> dict[str, Any]:
    repo = parse_repo(repo_url)
    return client.open_or_comment(repo=repo, branch=branch, base=base,
                                  title=title, body=body)
