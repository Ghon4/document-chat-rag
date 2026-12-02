"""Test doubles for the approve-and-execute path. Nothing here touches the network."""

from collections.abc import Sequence

from fastapi.testclient import TestClient

from python_ai.audit import InMemoryAuditLog
from python_ai.main import get_audit_log, get_proposal_store
from python_ai.proposals import InMemoryProposalStore
from python_ai.schemas import IssueResult


class FakeIssueCreator:
    """Stands in for the GitHub client and records every call it receives.

    Each call raises the next error in `errors` if any are left, and otherwise
    answers with a new issue.
    """

    def __init__(self, errors: Sequence[Exception] = ()) -> None:
        self.errors = list(errors)
        self.calls: list[tuple[str, str, str]] = []

    def create_issue(self, repo: str, title: str, body: str) -> IssueResult:
        self.calls.append((repo, title, body))
        if self.errors:
            raise self.errors.pop(0)
        number = len(self.calls)
        return IssueResult(issue_url=f"https://github.com/{repo}/issues/{number}", issue_number=number)


def use_in_memory_storage(client: TestClient) -> tuple[InMemoryProposalStore, InMemoryAuditLog]:
    """Point the client's proposal store and audit log at memory, so no database is needed."""
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_proposal_store] = lambda: store
    overrides[get_audit_log] = lambda: audit
    return store, audit
