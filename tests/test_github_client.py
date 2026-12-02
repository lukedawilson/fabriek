"""GitHub client tests with the network boundary replaced (unit 6, step 6)."""

from __future__ import annotations

import json

import pytest

from fabriek.cluster.github_client import (GitHubClient, GitHubError,
                                           parse_repo, post_report)


class _Response:
    def __init__(self, payload):
        self._body = json.dumps(payload).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


class _Recorder:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def __call__(self, request):
        self.requests.append((request.method, request.full_url,
                              json.loads(request.data) if request.data else None))
        return _Response(self.responses.pop(0))


def test_parse_repo_forms():
    assert parse_repo("https://github.com/acme/widgets.git") == "acme/widgets"
    assert parse_repo("git@github.com:acme/widgets.git") == "acme/widgets"
    with pytest.raises(GitHubError):
        parse_repo("nonsense")


def test_existing_pr_gets_a_comment_not_a_second_pr():
    opener = _Recorder([
        [{"number": 7, "html_url": "http://pr/7"}],
        {"html_url": "http://comment/1"},
    ])
    client = GitHubClient("token", opener=opener)
    result = client.open_or_comment(repo="acme/widgets", branch="loop/x",
                                    base="main", title="t", body="report")
    assert result["action"] == "comment"
    assert result["number"] == 7
    assert opener.requests[1][0] == "POST"
    assert "/issues/7/comments" in opener.requests[1][1]


def test_absent_pr_is_opened_once():
    opener = _Recorder([
        [],
        {"number": 9, "html_url": "http://pr/9"},
    ])
    client = GitHubClient("token", opener=opener)
    result = client.open_or_comment(repo="acme/widgets", branch="loop/x",
                                    base="main", title="t", body="b")
    assert result["action"] == "opened"
    assert opener.requests[1][0] == "POST"
    assert opener.requests[1][2] == {
        "head": "loop/x", "base": "main", "title": "t", "body": "b"}


def test_post_report_uses_the_repo_from_the_url():
    opener = _Recorder([[], {"number": 1, "html_url": "http://pr/1"}])
    client = GitHubClient("token", opener=opener)
    post_report(client=client, repo_url="https://github.com/acme/widgets",
                branch="loop/x", base="main", title="t", body="b")
    assert opener.requests[0][1].startswith(
        "https://api.github.com/repos/acme/widgets/pulls")


def test_missing_token_is_refused():
    with pytest.raises(GitHubError):
        GitHubClient("")


def test_missing_pull_request_scope_is_a_loud_error():
    import io
    import urllib.error

    from fabriek.cluster.github_client import GitHubClient, GitHubError

    def scope_denied(_request):
        raise urllib.error.HTTPError(
            "https://api.github.com/repos/acme/widgets/pulls", 403,
            "Forbidden", {}, io.BytesIO(
                b'{"message": "Resource not accessible: pull requests"}'))

    client = GitHubClient("token", opener=scope_denied)
    with pytest.raises(GitHubError, match="pull-request scope"):
        client.find_pull_request("acme/widgets", "loop/x")
