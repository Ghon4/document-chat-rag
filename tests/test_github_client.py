"""The one-call GitHub client, tested against a mock transport. No network."""

import json

import httpx
import pytest

from python_ai.github_client import GitHubError, GitHubIssueClient
from python_ai.policy import PolicyViolation
from python_ai.schemas import IssueResult

REPO = "mghon/python-ai"
TOKEN = "github_pat_SECRET_TOKEN_VALUE"
ISSUE_URL = "https://github.com/mghon/python-ai/issues/12"


class Recorder:
    """A handler for the mock transport that records requests and answers with a fixed response."""

    def __init__(self, response: httpx.Response | Exception | None = None) -> None:
        self.response = response or httpx.Response(201, json={"html_url": ISSUE_URL, "number": 12})
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def client_for(recorder: Recorder, repo: str = REPO) -> GitHubIssueClient:
    return GitHubIssueClient(repo, TOKEN, transport=httpx.MockTransport(recorder))


def test_it_sends_one_authenticated_post_to_the_issues_endpoint_of_the_repo() -> None:
    recorder = Recorder()

    result = client_for(recorder).create_issue(REPO, "A title", "A body")

    assert len(recorder.requests) == 1
    request = recorder.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://api.github.com/repos/mghon/python-ai/issues"
    assert request.headers["authorization"] == f"Bearer {TOKEN}"
    assert request.headers["accept"] == "application/vnd.github+json"
    assert json.loads(request.content) == {"title": "A title", "body": "A body"}
    assert result == IssueResult(issue_url=ISSUE_URL, issue_number=12)


def test_the_request_has_a_timeout() -> None:
    recorder = Recorder()

    client_for(recorder).create_issue(REPO, "t", "b")

    timeout = recorder.requests[0].extensions["timeout"]
    assert timeout["read"] is not None
    assert timeout["connect"] is not None


def test_a_repo_other_than_the_configured_one_is_refused_before_any_request() -> None:
    recorder = Recorder()

    with pytest.raises(PolicyViolation, match="repo"):
        client_for(recorder).create_issue("someone-else/python-ai", "t", "b")

    assert recorder.requests == []


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (401, "token"),
        (403, "token"),
        (404, "repository"),
        (422, "not accept"),
        (500, "status 500"),
        (502, "status 502"),
    ],
)
def test_an_error_answer_becomes_a_fixed_message_that_leaks_nothing(status: int, words: str) -> None:
    body = {"message": "Bad credentials LEAKED-BODY", "echo": TOKEN}
    recorder = Recorder(httpx.Response(status, json=body))

    with pytest.raises(GitHubError) as caught:
        client_for(recorder).create_issue(REPO, "t", "b")

    message = str(caught.value)
    assert words in message
    assert TOKEN not in message
    assert "LEAKED-BODY" not in message
    assert len(recorder.requests) == 1  # no retry: a second request could make a second issue


def test_a_timeout_is_reported_and_never_retried() -> None:
    recorder = Recorder(httpx.ReadTimeout("too slow"))

    with pytest.raises(GitHubError, match="did not answer"):
        client_for(recorder).create_issue(REPO, "t", "b")

    assert len(recorder.requests) == 1


def test_a_network_failure_is_reported_without_its_detail() -> None:
    recorder = Recorder(httpx.ConnectError(f"cannot connect with {TOKEN}"))

    with pytest.raises(GitHubError) as caught:
        client_for(recorder).create_issue(REPO, "t", "b")

    assert "Could not reach GitHub" in str(caught.value)
    assert TOKEN not in str(caught.value)


@pytest.mark.parametrize(
    "answer",
    [
        {"number": 12},
        {"html_url": ISSUE_URL},
        {"html_url": ISSUE_URL, "number": "twelve"},
        {"html_url": "https://evil.example/mghon/python-ai/issues/12", "number": 12},
        {"html_url": "https://github.com/someone-else/repo/issues/12", "number": 12},
        {"html_url": 5, "number": 12},
        [],
    ],
    ids=["no url", "no number", "number is text", "url on another host", "url in another repo", "url is a number", "list"],
)
def test_a_success_answer_that_is_not_the_expected_shape_is_an_error(answer: object) -> None:
    recorder = Recorder(httpx.Response(201, json=answer))

    with pytest.raises(GitHubError, match="unexpected"):
        client_for(recorder).create_issue(REPO, "t", "b")


def test_an_answer_that_is_not_json_is_an_error() -> None:
    recorder = Recorder(httpx.Response(201, text="<html>nope</html>"))

    with pytest.raises(GitHubError, match="unexpected"):
        client_for(recorder).create_issue(REPO, "t", "b")


def test_the_token_is_not_in_the_repr() -> None:
    assert TOKEN not in repr(client_for(Recorder()))


@pytest.mark.parametrize("token", ["", "   "])
def test_a_blank_token_is_not_accepted(token: str) -> None:
    with pytest.raises(ValueError, match="token"):
        GitHubIssueClient(REPO, token)
