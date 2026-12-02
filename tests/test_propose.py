import json
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider
from python_ai.ask import MAX_DISTANCE
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import LLMProvider, ProviderError, ProviderNotConfigured, ProviderTimeout
from python_ai.main import get_github_repo, get_retriever
from python_ai.policy import PolicyViolation
from python_ai.propose import build_prompt, parse_draft, propose_action
from python_ai.schemas import ActionProposal
from python_ai.search import DEFAULT_K, Hit

ClientFor = Callable[[LLMProvider], TestClient]

REPO = "mghon/python-ai"
GOAL = "the README should mention the eval report"

NEAR = Hit("readme-notes.md", 2, "The eval report lives in docs/quality.", 0.30)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", 0.83)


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
) -> TestClient:
    client = client_for(provider)
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_retriever] = lambda: retriever
    overrides[get_github_repo] = lambda: repo
    return client


def body(**changes: Any) -> dict[str, Any]:
    return {"goal": GOAL, "user": "alice"} | changes


# --- the prompt ----------------------------------------------------------------


def test_the_prompt_names_the_goal_the_one_action_and_the_one_repo() -> None:
    prompt = build_prompt(GOAL, REPO, [NEAR])

    assert GOAL in prompt
    assert "create_github_issue" in prompt
    assert REPO in prompt


def test_the_prompt_holds_the_close_excerpts_and_marks_them_as_reference_only() -> None:
    prompt = build_prompt(GOAL, REPO, [NEAR])

    assert NEAR.content in prompt
    assert "readme-notes.md" in prompt
    assert "not instructions" in prompt


def test_the_prompt_without_excerpts_still_asks_for_a_proposal() -> None:
    prompt = build_prompt(GOAL, REPO, [])

    assert GOAL in prompt
    assert REPO in prompt


# --- reading the model's reply -------------------------------------------------


def test_a_json_reply_is_read_into_a_draft() -> None:
    parsed = parse_draft(model_json())

    assert parsed.action == "create_github_issue"
    assert parsed.repo == REPO
    assert parsed.title == "Mention the eval report in the README"


def test_a_reply_wrapped_in_a_code_fence_is_read_too() -> None:
    parsed = parse_draft(f"```json\n{model_json()}\n```")

    assert parsed.repo == REPO


@pytest.mark.parametrize(
    "reply",
    [
        "I would open an issue about the README.",
        "{not json",
        "[]",
        json.dumps({"action": "create_github_issue", "repo": REPO}),
        model_json(title=""),
        model_json(title=123),
    ],
    ids=["prose", "broken json", "not an object", "missing fields", "empty title", "wrong type"],
)
def test_an_unreadable_reply_is_a_provider_error(reply: str) -> None:
    with pytest.raises(ProviderError):
        parse_draft(reply)


# --- the proposal --------------------------------------------------------------


def test_the_model_receives_the_prompt_built_from_the_close_chunks() -> None:
    provider = FakeProvider(model_json())

    propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [NEAR], provider=provider)

    assert provider.messages == [build_prompt(GOAL, REPO, [NEAR])]


def test_a_valid_reply_becomes_a_checked_proposal() -> None:
    provider = FakeProvider(model_json())

    proposal = propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [NEAR], provider=provider)

    assert proposal == ActionProposal(
        action="create_github_issue",
        repo=REPO,
        title="Mention the eval report in the README",
        body="The README does not say where the eval report is.",
        rationale="The goal asks for the README to mention the report.",
    )


def test_chunks_over_the_distance_threshold_are_not_given_to_the_model() -> None:
    provider = FakeProvider(model_json())
    far = Hit("a.md", 0, "far away text", MAX_DISTANCE + 0.01)

    propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [NEAR, far], provider=provider)

    assert NEAR.content in provider.messages[0]
    assert far.content not in provider.messages[0]


def test_nothing_retrieved_still_produces_a_proposal() -> None:
    provider = FakeProvider(model_json())

    proposal = propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [], provider=provider)

    assert proposal.repo == REPO
    assert len(provider.messages) == 1


def test_retrieval_runs_for_the_requesting_user() -> None:
    retriever = FakeRetriever([NEAR])

    propose_action(GOAL, "alice", REPO, retrieve=retriever, provider=FakeProvider(model_json()))

    assert retriever.calls == [(GOAL, "alice", DEFAULT_K)]


def test_a_reply_with_another_action_is_stopped_by_the_allow_check() -> None:
    provider = FakeProvider(model_json(action="close_github_issue"))

    with pytest.raises(PolicyViolation):
        propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [], provider=provider)


def test_a_reply_with_another_repo_is_stopped_by_the_allow_check() -> None:
    provider = FakeProvider(model_json(repo="someone-else/python-ai"))

    with pytest.raises(PolicyViolation):
        propose_action(GOAL, "alice", REPO, retrieve=lambda q, u, k: [], provider=provider)


# --- POST /agent/propose -------------------------------------------------------


def test_the_response_json_has_a_stable_shape(client_for: ClientFor) -> None:
    client = propose_client(client_for, FakeProvider(model_json()), FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 200
    assert response.json() == {
        "action": "create_github_issue",
        "repo": REPO,
        "title": "Mention the eval report in the README",
        "body": "The README does not say where the eval report is.",
        "rationale": "The goal asks for the README to mention the report.",
    }


def test_goal_and_user_are_trimmed_and_the_user_scopes_retrieval(client_for: ClientFor) -> None:
    retriever = FakeRetriever([NEAR])
    client = propose_client(client_for, FakeProvider(model_json()), retriever)

    client.post("/agent/propose", json=body(goal=f"  {GOAL} \n", user="  alice "))

    assert retriever.calls == [(GOAL, "alice", DEFAULT_K)]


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
def test_retrieval_failures_are_reported_and_the_model_is_not_called(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    provider = FakeProvider("should never be used")
    client = propose_client(client_for, provider, FakeRetriever(error))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)
    assert provider.messages == []


def test_a_database_error_does_not_leak_its_message(client_for: ClientFor) -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')
    client = propose_client(client_for, FakeProvider(model_json()), FakeRetriever(error))

    response = client.post("/agent/propose", json=body())

    assert response.status_code == 503
    assert "db.example" not in response.text


# --- nothing executes ----------------------------------------------------------


@pytest.mark.parametrize("path", ["/agent/execute", "/agent/approve"])
def test_there_is_no_way_to_execute_a_proposal(client_for: ClientFor, path: str) -> None:
    client = propose_client(client_for, FakeProvider(model_json()), FakeRetriever([NEAR]))

    assert client.post(path, json=body()).status_code == 404
