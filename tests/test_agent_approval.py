"""Approve, reject, list: the only way anything is ever sent to GitHub.

Everything runs in memory with a fake GitHub client that records its calls, so
"exactly once" and "never" are things the tests can count.
"""

import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from approval_support import FakeIssueCreator
from fakes import FakeProvider
from python_ai.approval import ProposalConflict, execute_proposal
from python_ai.audit import InMemoryAuditLog
from python_ai.github_client import GitHubError, GitHubIssueClient
from python_ai.llm import LLMProvider
from python_ai.main import get_audit_log, get_github_repo, get_issue_creator, get_proposal_store
from python_ai.policy import PolicyViolation
from python_ai.proposals import InMemoryProposalStore, StoredProposal
from python_ai.schemas import ActionProposal

ClientFor = Callable[[LLMProvider], TestClient]

REPO = "mghon/python-ai"
TOKEN = "github_pat_SECRET_TOKEN_VALUE"
TITLE = "Mention the eval report in the README"
BODY = "The README does not say where the eval report is."


def proposal(**changes: Any) -> ActionProposal:
    fields: dict[str, Any] = {
        "action": "create_github_issue",
        "repo": REPO,
        "title": TITLE,
        "body": BODY,
        "rationale": "The goal asks for the README to mention the report.",
    }
    return ActionProposal(**(fields | changes))


@dataclass
class Harness:
    client: TestClient
    store: InMemoryProposalStore
    audit: InMemoryAuditLog
    github: FakeIssueCreator

    def seed(self, user: str = "alice", **changes: Any) -> StoredProposal:
        return self.store.add(user, proposal(**changes))

    def execute(self, proposal_id: str, user: str = "alice") -> Any:
        return self.client.post("/agent/execute", json={"proposal_id": proposal_id, "user": user})

    def reject(self, proposal_id: str, user: str = "alice") -> Any:
        return self.client.post("/agent/reject", json={"proposal_id": proposal_id, "user": user})

    def decisions(self, user: str = "alice") -> list[str]:
        return [entry.decision for entry in self.audit.list_for(user)]


def build(
    client_for: ClientFor,
    *,
    github: FakeIssueCreator | None = None,
    repo: str | None = REPO,
    real_github_dependency: bool = False,
) -> Harness:
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    fake = github or FakeIssueCreator()
    client = client_for(FakeProvider("the model is never asked here"))
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_proposal_store] = lambda: store
    overrides[get_audit_log] = lambda: audit
    overrides[get_github_repo] = lambda: repo
    if not real_github_dependency:
        overrides[get_issue_creator] = lambda: fake
    return Harness(client=client, store=store, audit=audit, github=fake)


# --- approve: exactly one request ----------------------------------------------


def test_approving_creates_exactly_one_issue_from_the_stored_text(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    response = h.execute(saved.id)

    assert response.status_code == 200
    assert h.github.calls == [(REPO, TITLE, BODY)]
    assert response.json() == {
        "id": saved.id,
        "status": "executed",
        "action": "create_github_issue",
        "repo": REPO,
        "title": TITLE,
        "body": BODY,
        "rationale": "The goal asks for the README to mention the report.",
        "issue_url": f"https://github.com/{REPO}/issues/1",
        "issue_number": 1,
        "error": None,
    }
    assert h.store.get("alice", saved.id).status == "executed"


def test_a_duplicate_approve_returns_the_stored_result_and_sends_nothing(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    first = h.execute(saved.id)
    second = h.execute(saved.id)
    third = h.execute(saved.id)

    assert first.status_code == second.status_code == third.status_code == 200
    assert second.json() == first.json() == third.json()
    assert len(h.github.calls) == 1
    assert h.decisions() == ["executed"]


def test_an_approval_in_flight_is_not_started_a_second_time(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()
    h.store.transition("alice", saved.id, "approved")  # another request claimed it and has not finished

    response = h.execute(saved.id)

    assert response.status_code == 409
    assert "already being executed" in response.json()["detail"]
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "approved"


def test_simultaneous_approvals_still_create_one_issue() -> None:
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    github = FakeIssueCreator()
    saved = store.add("alice", proposal())
    start = threading.Barrier(8)

    def approve() -> str:
        start.wait()
        try:
            return execute_proposal("alice", saved.id, repo=REPO, store=store, audit=audit, github=github).status
        except ProposalConflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _: approve(), range(8)))

    assert len(github.calls) == 1
    assert set(outcomes) <= {"executed", "conflict"}
    assert "executed" in outcomes
    assert store.get("alice", saved.id).status == "executed"
    assert [entry.decision for entry in audit.list_for("alice")] == ["executed"]


# --- reject: nothing is sent ---------------------------------------------------


def test_rejecting_records_the_decision_and_sends_nothing(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    response = h.reject(saved.id)

    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["issue_url"] is None
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "rejected"


def test_a_rejected_proposal_can_never_be_executed(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()
    h.reject(saved.id)

    response = h.execute(saved.id)

    assert response.status_code == 409
    assert "rejected" in response.json()["detail"]
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "rejected"


def test_an_executed_proposal_cannot_be_rejected_afterwards(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()
    h.execute(saved.id)

    response = h.reject(saved.id)

    assert response.status_code == 409
    assert h.store.get("alice", saved.id).status == "executed"
    assert h.decisions() == ["executed"]


def test_rejecting_twice_is_a_conflict_and_records_one_decision(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    assert h.reject(saved.id).status_code == 200
    assert h.reject(saved.id).status_code == 409
    assert h.decisions() == ["rejected"]


# --- the audit log on every path -----------------------------------------------


def test_a_successful_execution_is_audited_with_the_issue(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    h.execute(saved.id)

    [entry] = h.audit.list_for("alice")
    assert entry.decision == "executed"
    assert entry.proposal is not None
    assert entry.proposal["id"] == saved.id
    assert entry.proposal["title"] == TITLE
    assert entry.result == {"issue_url": f"https://github.com/{REPO}/issues/1", "issue_number": 1}
    assert entry.error is None


def test_a_rejection_is_audited(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    h.reject(saved.id)

    [entry] = h.audit.list_for("alice")
    assert entry.decision == "rejected"
    assert entry.proposal is not None
    assert entry.proposal["id"] == saved.id
    assert entry.result is None


def test_a_failed_execution_is_audited_with_its_error(client_for: ClientFor) -> None:
    message = "GitHub rejected the token. Check GITHUB_TOKEN."
    h = build(client_for, github=FakeIssueCreator([GitHubError(message)]))
    saved = h.seed()

    h.execute(saved.id)

    [entry] = h.audit.list_for("alice")
    assert entry.decision == "failed"
    assert entry.error == message
    assert entry.result is None
    assert entry.proposal is not None
    assert entry.proposal["id"] == saved.id


def test_each_user_only_has_their_own_audit_rows(client_for: ClientFor) -> None:
    h = build(client_for)
    mine = h.seed("alice")
    theirs = h.seed("bob")

    h.execute(mine.id, "alice")
    h.reject(theirs.id, "bob")

    assert h.decisions("alice") == ["executed"]
    assert h.decisions("bob") == ["rejected"]


# --- a failed call, and the retry ----------------------------------------------


def test_a_github_failure_is_a_502_with_the_fixed_message_and_the_proposal_is_marked_failed(
    client_for: ClientFor,
) -> None:
    message = "GitHub could not find the repository, or the token cannot see it."
    h = build(client_for, github=FakeIssueCreator([GitHubError(message)]))
    saved = h.seed()

    response = h.execute(saved.id)

    assert response.status_code == 502
    assert response.json()["detail"] == message
    stored = h.store.get("alice", saved.id)
    assert stored.status == "failed"
    assert stored.error == message
    assert stored.result is None


def test_an_unexpected_error_is_reported_without_its_text(client_for: ClientFor) -> None:
    h = build(client_for, github=FakeIssueCreator([RuntimeError(f"boom {TOKEN}")]))
    saved = h.seed()

    response = h.execute(saved.id)

    assert response.status_code == 502
    assert TOKEN not in response.text
    assert "boom" not in response.text
    stored = h.store.get("alice", saved.id)
    assert stored.status == "failed"
    assert TOKEN not in (stored.error or "")
    assert TOKEN not in (h.audit.list_for("alice")[0].error or "")


def test_a_failed_proposal_can_be_tried_again_and_then_executes_once(client_for: ClientFor) -> None:
    h = build(client_for, github=FakeIssueCreator([GitHubError("GitHub did not answer in time.")]))
    saved = h.seed()

    failed = h.execute(saved.id)
    retried = h.execute(saved.id)
    again = h.execute(saved.id)

    assert failed.status_code == 502
    assert retried.status_code == again.status_code == 200
    assert retried.json()["status"] == "executed"
    assert retried.json()["error"] is None
    assert again.json() == retried.json()
    assert len(h.github.calls) == 2  # the failed attempt and the one that worked
    assert h.decisions() == ["failed", "executed"]


def test_a_failed_proposal_cannot_be_rejected(client_for: ClientFor) -> None:
    h = build(client_for, github=FakeIssueCreator([GitHubError("GitHub did not answer in time.")]))
    saved = h.seed()
    h.execute(saved.id)

    assert h.reject(saved.id).status_code == 409
    assert h.store.get("alice", saved.id).status == "failed"


# --- out of bounds: refused even when forced -----------------------------------


def forced_cases() -> list[tuple[str, dict[str, Any]]]:
    return [("another repo", {"repo": "someone-else/python-ai"}), ("another action", {"action": "close_github_issue"})]


def forced(h: Harness, changes: dict[str, Any], *, approved_first: bool = False) -> StoredProposal:
    """Put a proposal that never passed the allow-check straight into the store."""
    bad = ActionProposal.model_construct(**(proposal().model_dump() | changes))
    saved = h.store.add("alice", bad)
    if approved_first:
        h.store.transition("alice", saved.id, "approved")
    return saved


@pytest.mark.parametrize("changes", [case[1] for case in forced_cases()], ids=[case[0] for case in forced_cases()])
@pytest.mark.parametrize("approved_first", [False, True], ids=["pending", "already approved"])
def test_an_out_of_bounds_proposal_cannot_execute_even_if_forced_into_the_store(
    client_for: ClientFor,
    changes: dict[str, Any],
    approved_first: bool,
) -> None:
    h = build(client_for)
    saved = forced(h, changes, approved_first=approved_first)
    status_before = h.store.get("alice", saved.id).status

    response = h.execute(saved.id)

    assert response.status_code == 403
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == status_before
    assert h.decisions() == ["refused"]
    for value in changes.values():
        assert value not in response.text


def test_execute_itself_refuses_a_proposal_for_another_repo() -> None:
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    github = FakeIssueCreator()
    saved = store.add("alice", proposal(repo="someone-else/python-ai"))

    with pytest.raises(PolicyViolation, match="repo"):
        execute_proposal("alice", saved.id, repo=REPO, store=store, audit=audit, github=github)

    assert github.calls == []
    assert [entry.decision for entry in audit.list_for("alice")] == ["refused"]


def test_the_real_client_also_refuses_another_repo_so_the_check_is_there_twice() -> None:
    store = InMemoryProposalStore()
    saved = store.add("alice", proposal(repo="someone-else/python-ai"))
    stored = store.get("alice", saved.id)
    client = GitHubIssueClient(REPO, TOKEN)  # no transport: any real request would hit the blocked network

    with pytest.raises(PolicyViolation):
        client.create_issue(stored.proposal.repo, stored.proposal.title, stored.proposal.body)


# --- ownership and bad input ---------------------------------------------------


@pytest.mark.parametrize("path", ["/agent/execute", "/agent/reject"])
def test_another_users_proposal_looks_like_an_unknown_one(client_for: ClientFor, path: str) -> None:
    h = build(client_for)
    saved = h.seed("alice")

    response = h.client.post(path, json={"proposal_id": saved.id, "user": "bob"})
    unknown = h.client.post(path, json={"proposal_id": "0" * 32, "user": "bob"})

    assert response.status_code == unknown.status_code == 404
    assert response.json() == unknown.json()
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "pending"
    assert h.audit.list_for("alice") == []


@pytest.mark.parametrize("path", ["/agent/execute", "/agent/reject"])
@pytest.mark.parametrize(
    "payload",
    [
        {"user": "alice"},
        {"proposal_id": "abc"},
        {"proposal_id": "", "user": "alice"},
        {"proposal_id": "   ", "user": "alice"},
        {"proposal_id": "abc", "user": ""},
        {"proposal_id": "a" * 101, "user": "alice"},
        {"proposal_id": 7, "user": "alice"},
    ],
)
def test_a_bad_request_is_a_422_and_nothing_happens(client_for: ClientFor, path: str, payload: dict[str, Any]) -> None:
    h = build(client_for)
    saved = h.seed()

    assert h.client.post(path, json=payload).status_code == 422

    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "pending"
    assert h.audit.list_for("alice") == []


def test_there_is_no_separate_approve_route_and_no_flag_that_skips_approval(client_for: ClientFor) -> None:
    h = build(client_for)
    saved = h.seed()

    for path in ("/agent/approve", f"/agent/proposals/{saved.id}/approve"):
        assert h.client.post(path, json={"proposal_id": saved.id, "user": "alice"}).status_code in (404, 405)
    for extra in ({"auto_approve": True}, {"approved": True}, {"force": True}):
        body = {"proposal_id": saved.id, "user": "alice"} | extra
        assert h.client.post("/agent/execute", json=body).status_code == 422

    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "pending"


# --- not configured ------------------------------------------------------------


def test_without_a_token_execute_is_a_503_and_changes_nothing(
    client_for: ClientFor,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GITHUB_REPO", REPO)
    h = build(client_for, real_github_dependency=True)
    saved = h.seed()

    response = h.execute(saved.id)

    assert response.status_code == 503
    assert "GITHUB_TOKEN" in response.json()["detail"]
    assert h.store.get("alice", saved.id).status == "pending"
    assert h.audit.list_for("alice") == []


def test_without_a_repo_execute_is_a_503_and_sends_nothing(client_for: ClientFor) -> None:
    h = build(client_for, repo=None)
    saved = h.seed()

    response = h.execute(saved.id)

    assert response.status_code == 503
    assert "GITHUB_REPO" in response.json()["detail"]
    assert h.github.calls == []
    assert h.store.get("alice", saved.id).status == "pending"


def test_the_real_client_is_built_from_the_environment_and_hides_its_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPO", REPO)
    monkeypatch.setenv("GITHUB_TOKEN", TOKEN)

    creator = get_issue_creator()

    assert isinstance(creator, GitHubIssueClient)
    assert TOKEN not in repr(creator)


# --- listing -------------------------------------------------------------------


def test_the_list_holds_only_the_users_own_proposals_newest_first(client_for: ClientFor) -> None:
    h = build(client_for)
    first = h.seed("alice", title="First")
    h.seed("bob", title="Bobs")
    second = h.seed("alice", title="Second")
    h.execute(first.id)

    response = h.client.get("/agent/proposals", params={"user": "alice"})

    assert response.status_code == 200
    proposals = response.json()["proposals"]
    assert [item["id"] for item in proposals] == [second.id, first.id]
    assert [item["status"] for item in proposals] == ["pending", "executed"]
    assert proposals[0]["issue_url"] is None
    assert proposals[1]["issue_url"] == f"https://github.com/{REPO}/issues/1"
    assert set(proposals[0]) == {
        "id", "status", "action", "repo", "title", "body", "rationale", "issue_url", "issue_number", "error",
    }


def test_the_list_for_a_user_with_nothing_is_empty(client_for: ClientFor) -> None:
    h = build(client_for)

    response = h.client.get("/agent/proposals", params={"user": "nobody"})

    assert response.json() == {"proposals": []}


@pytest.mark.parametrize("params", [{}, {"user": ""}, {"user": "   "}, {"user": "u" * 101}])
def test_the_list_needs_a_user(client_for: ClientFor, params: dict[str, str]) -> None:
    h = build(client_for)

    assert h.client.get("/agent/proposals", params=params).status_code == 422
