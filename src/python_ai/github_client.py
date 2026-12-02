"""The one GitHub call the agent may make: create an issue in the configured repo.

This is the only code that talks to GitHub and the only code that reads
GITHUB_TOKEN. It can reach one endpoint,

    POST https://api.github.com/repos/{owner}/{name}/issues

and the repo in that path is the one it was built with, never one it is handed.
It sends one request per call and does not retry: if the answer is lost, a
second request could create a second issue, so a person decides whether to try
again.

Every failure becomes a GitHubError with a fixed message. The message never
holds the token, the response body or the exception text, only what the status
code means. The one thing kept from a success is the issue's URL and number.
"""

import logging
from typing import Protocol

import httpx
from pydantic import BaseModel, StrictInt, StrictStr, ValidationError

from python_ai.policy import check_repo
from python_ai.schemas import IssueResult

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
GITHUB_API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 15.0

UNEXPECTED_ANSWER = "GitHub sent an unexpected answer."
NO_ANSWER = "GitHub did not answer in time. Check the repository before retrying."
UNREACHABLE = "Could not reach GitHub."


class GitHubError(Exception):
    """The call did not create an issue. The message is fixed text for the user."""


class IssueCreator(Protocol):
    def create_issue(self, repo: str, title: str, body: str) -> IssueResult:
        """Create the issue, or raise GitHubError. Raises PolicyViolation for another repo."""


class _Created(BaseModel):
    html_url: StrictStr
    number: StrictInt


class GitHubIssueClient:
    """Creates issues in one repository with one token."""

    def __init__(
        self,
        repo: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        token = token.strip()
        if not token:
            raise ValueError("A GitHub token is required.")
        self._repo = repo
        self._token = token
        self._transport = transport
        self._timeout = timeout

    def __repr__(self) -> str:
        return f"GitHubIssueClient(repo={self._repo!r})"

    def create_issue(self, repo: str, title: str, body: str) -> IssueResult:
        # Checked again here, so this client cannot be pointed at another repo
        # even by code that skipped the check in policy.py.
        check_repo(repo, self._repo)
        try:
            with httpx.Client(transport=self._transport, timeout=self._timeout) as http:
                response = http.post(
                    f"{GITHUB_API}/repos/{self._repo}/issues",
                    headers={
                        "Authorization": f"Bearer {self._token}",
                        "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": GITHUB_API_VERSION,
                    },
                    json={"title": title, "body": body},
                )
        except httpx.TimeoutException:
            logger.warning("github issue call timed out")
            raise GitHubError(NO_ANSWER) from None
        except httpx.HTTPError as exc:
            # The exception text is not logged or passed on: it can echo the request.
            logger.warning("github issue call failed: %s", type(exc).__name__)
            raise GitHubError(UNREACHABLE) from None
        if response.status_code != 201:
            logger.warning("github refused the issue status=%d", response.status_code)
            raise GitHubError(_message_for(response.status_code))
        return self._read(response)

    def _read(self, response: httpx.Response) -> IssueResult:
        try:
            created = _Created.model_validate(response.json())
        except (ValueError, ValidationError):
            logger.warning("github sent an answer that is not an issue")
            raise GitHubError(UNEXPECTED_ANSWER) from None
        if not created.html_url.startswith(f"https://github.com/{self._repo}/issues/"):
            logger.warning("github sent an issue url outside the configured repo")
            raise GitHubError(UNEXPECTED_ANSWER)
        logger.info("github issue created number=%d", created.number)
        return IssueResult(issue_url=created.html_url, issue_number=created.number)


def _message_for(status: int) -> str:
    if status == 401:
        return "GitHub rejected the token. Check GITHUB_TOKEN."
    if status == 403:
        return "GitHub refused the request. Check that the token can write issues in the repository."
    if status == 404:
        return "GitHub could not find the repository, or the token cannot see it."
    if status == 422:
        return "GitHub did not accept the issue."
    return f"GitHub answered with an error (status {status})."
