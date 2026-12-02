import json
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from approval_support import FakeIssueCreator
from fakes import FakeProvider, ScriptedProvider
from graph_support import InProcessTools
from python_ai.audit import InMemoryAuditLog
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import LLMProvider, ProviderError, ProviderNotConfigured, ProviderTimeout
from python_ai.main import (
    get_audit_log,
    get_github_repo,
    get_issue_creator,
    get_proposal_store,
    get_retriever,
    get_tool_connector,
)
from python_ai.proposals import InMemoryProposalStore
from python_ai.search import DEFAULT_K, Hit

ClientFor = Callable[[LLMProvider], TestClient]

REPO = "mghon/python-ai"
GOAL = "the README should mention the eval report"

NEAR = Hit("readme-notes.md", 2, "The eval report lives in docs/quality.", 0.30)
SEARCH = json.dumps({"thought": "Look it up.", "tool": "search_docs", "args": {"query": "eval report"}})


def model_json(**changes: Any) -> str:
    fields: dict[str, Any] = {
        "action": "create_github_issue",
        "repo": REPO,
        "title": "Mention the eval report in the README",
        "body": "The README does not say where the eval report is.",
        "rationale": "The goal asks for the README to mention the report.",
    }
    return json.dumps(fields | changes)


class FakeRetriever:
    """Stands in for the database search and records how it was called."""

    def __init__(self, hits: list[Hit] | Exception) -> None:
        self.hits = hits
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, question: str, user: str, k: int) -> list[Hit]:
        self.calls.append((question, user, k))
        if isinstance(self.hits, Exception):
            raise self.hits
        return self.hits


def propose_client(
    client_for: ClientFor,
    provider: LLMProvider,
    retriever: FakeRetriever,
    repo: str | None = REPO,
    store: InMemoryProposalStore | None = None,
    audit: InMemoryAuditLog | None = None,
    github: FakeIssueCreator | None = None,
) -> TestClient:
    client = client_for(provider)
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_retriever] = lambda: retriever
    overrides[get_github_repo] = lambda: repo
    # Proposals and the audit log stay in memory here, and GitHub is a fake that counts calls.
    proposals = store or InMemoryProposalStore()
    log = audit or InMemoryAuditLog()
    creator = github or FakeIssueCreator()
    overrides[get_proposal_store] = lambda: proposals
    overrides[get_audit_log] = lambda: log
    overrides[get_issue_creator] = lambda: creator
    # The graph is the default engine. Its tools run in this process, on the same fake retriever.
    overrides[get_tool_connector] = lambda: InProcessTools(retriever)
    return client


def body(**changes: Any) -> dict[str, Any]:
    return {"goal": GOAL, "user": "alice"} | changes


# --- POST /agent/propose -------------------------------------------------------


def test_the_response_json_has_a_stable_shape(client_for: ClientFor) -> None:
    client = propose_client(client_for, FakeProvider(model_json()), FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 200
    payload = response.json()
    assert len(payload.pop("id")) == 32
    assert payload == {
        "status": "pending",
        "action": "create_github_issue",
        "repo": REPO,
        "title": "Mention the eval report in the README",
        "body": "The README does not say where the eval report is.",
        "rationale": "The goal asks for the README to mention the report.",
        "trace": [
            {
                "step": 1,
                "thought": "",
                "tool": None,
                "args": {},
                "observation": "Final proposal submitted.",
            }
        ],
    }


def test_goal_and_user_are_trimmed_and_the_user_scopes_retrieval(client_for: ClientFor) -> None:
    retriever = FakeRetriever([NEAR])
    provider = ScriptedProvider(SEARCH, model_json())
    client = propose_client(client_for, provider, retriever)

    client.post("/agent/propose", json=body(goal=f"  {GOAL} \n", user="  alice "))

    assert retriever.calls == [("eval report", "alice", DEFAULT_K)]
    assert f"Goal: {GOAL}" in provider.messages[0]


@pytest.mark.parametrize(
    "payload",
    [
        {"user": "alice"},
        {"goal": GOAL},
        {"goal": "", "user": "alice"},
        {"goal": "   ", "user": "alice"},
        {"goal": GOAL, "user": ""},
        {"goal": GOAL, "user": "  "},
        {"goal": "g" * 2001, "user": "alice"},
        {"goal": GOAL, "user": "u" * 101},
        {"goal": 42, "user": "alice"},
        {"goal": None, "user": "alice"},
    ],
    ids=[
        "no goal",
        "no user",
        "empty goal",
        "blank goal",
        "empty user",
        "blank user",
        "goal too long",
        "user too long",
        "goal is a number",
        "goal is null",
    ],
)
def test_a_bad_request_is_a_422_and_nothing_runs(client_for: ClientFor, payload: dict[str, Any]) -> None:
    provider = FakeProvider("should never be used")
    retriever = FakeRetriever([NEAR])
    client = propose_client(client_for, provider, retriever)

    response = client.post("/agent/propose", json=payload)

    assert response.status_code == 422
    assert retriever.calls == []
    assert provider.messages == []


@pytest.mark.parametrize(
    ("changes", "label"),
    [
        ({"action": "close_github_issue"}, "action"),
        ({"action": "run_shell"}, "action"),
        ({"repo": "someone-else/python-ai"}, "repo"),
    ],
)
def test_a_disallowed_proposal_never_reaches_the_response(
    client_for: ClientFor,
    changes: dict[str, str],
    label: str,
) -> None:
    client = propose_client(client_for, FakeProvider(model_json(**changes)), FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 403
    assert label in response.json()["detail"]
    for value in changes.values():
        assert value not in response.text
    assert "Mention the eval report" not in response.text


def test_without_a_configured_repo_nothing_runs(client_for: ClientFor) -> None:
    provider = FakeProvider("should never be used")
    retriever = FakeRetriever([NEAR])
    client = propose_client(client_for, provider, retriever, repo=None)

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 503
    assert "GITHUB_REPO" in response.json()["detail"]
    assert retriever.calls == []
    assert provider.messages == []


@pytest.mark.parametrize("reply", ["not json at all", "[]", ""])
def test_an_unreadable_model_reply_is_a_502(client_for: ClientFor, reply: str) -> None:
    client = propose_client(client_for, FakeProvider(reply), FakeRetriever([NEAR]))

    assert client.post("/agent/propose", json=body()).status_code == 502


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ProviderNotConfigured("The language model is not configured."), 503),
        (ProviderTimeout("The language model took too long to answer."), 504),
        (ProviderError("The language model returned an unreadable reply."), 502),
    ],
)
def test_model_failures_use_the_same_statuses_as_ask(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    client = propose_client(client_for, FakeProvider(error=error), FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (MissingDatabaseUrl("DATABASE_URL is not set. Add it to .env."), 503),
        (DatabaseUnavailable("Could not connect to the database."), 503),
        (ProviderTimeout("The language model took too long to answer."), 504),
    ],
)
def test_retrieval_failures_are_reported_and_the_loop_stops(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    provider = ScriptedProvider(SEARCH)
    client = propose_client(client_for, provider, FakeRetriever(error))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)
    assert len(provider.messages) == 1


def test_a_database_error_does_not_leak_its_message(client_for: ClientFor) -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')
    client = propose_client(client_for, ScriptedProvider(SEARCH), FakeRetriever(error))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 503
    assert "db.example" not in response.text


# --- stored, audited, and never executed here ----------------------------------


def test_the_proposal_is_stored_pending_for_the_user_and_audited_as_proposed(client_for: ClientFor) -> None:
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    client = propose_client(
        client_for, FakeProvider(model_json()), FakeRetriever([NEAR]), store=store, audit=audit
    )

    response = client.post("/agent/propose", json=body())

    proposal_id = response.json()["id"]
    stored = store.get("alice", proposal_id)
    assert stored.status == "pending"
    assert stored.proposal.title == "Mention the eval report in the README"
    assert store.list_for("bob") == []
    [entry] = audit.list_for("alice")
    assert entry.decision == "proposed"
    assert entry.proposal is not None
    assert entry.proposal["id"] == proposal_id
    assert entry.proposal["repo"] == REPO


def test_proposing_never_calls_github(client_for: ClientFor) -> None:
    github = FakeIssueCreator()
    client = propose_client(
        client_for, FakeProvider(model_json()), FakeRetriever([NEAR]), github=github
    )

    assert client.post("/agent/propose", json=body()).status_code == 200

    assert github.calls == []


def test_a_refused_proposal_is_audited_and_not_stored(client_for: ClientFor) -> None:
    store = InMemoryProposalStore()
    audit = InMemoryAuditLog()
    client = propose_client(
        client_for,
        FakeProvider(model_json(repo="someone-else/python-ai")),
        FakeRetriever([NEAR]),
        store=store,
        audit=audit,
    )

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 403
    assert store.list_for("alice") == []
    [entry] = audit.list_for("alice")
    assert entry.decision == "refused"
    assert entry.proposal is None
    assert entry.error == response.json()["detail"]
    assert "someone-else" not in (entry.error or "")


def test_there_is_no_separate_approve_route(client_for: ClientFor) -> None:
    client = propose_client(client_for, FakeProvider(model_json()), FakeRetriever([NEAR]))

    assert client.post("/agent/approve", json=body()).status_code == 404
