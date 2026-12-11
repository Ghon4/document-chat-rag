import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import python_ai.agent
import python_ai.tools
from approval_support import use_in_memory_storage
from fakes import ScriptedProvider
from python_ai.agent import (
    MAX_AGENT_STEPS,
    MAX_OBSERVATION_CHARS,
    StepLimitReached,
    run_agent,
)
from python_ai.llm import LLMProvider, ProviderError
from python_ai.main import get_agent_engine, get_github_repo, get_retriever
from python_ai.policy import PolicyViolation
from python_ai.schemas import ActionProposal
from python_ai.search import DEFAULT_K, Hit

ClientFor = Callable[[LLMProvider], TestClient]

REPO = "mghon/python-ai"
GOAL = "the README should mention the eval report"

NEAR = Hit("readme-notes.md", 2, "The eval report lives in docs/quality.", 0.30)

PROPOSAL = {
    "action": "create_github_issue",
    "repo": REPO,
    "title": "Mention the eval report in the README",
    "body": "The README does not say where the eval report is.",
    "rationale": "The goal asks for the README to mention the report.",
}


def call(tool: str, thought: str = "I need more information.", **args: Any) -> str:
    """A scripted model reply that asks for one tool."""
    return json.dumps({"thought": thought, "tool": tool, "args": args})


def finish(thought: str = "I have enough.", **changes: Any) -> str:
    """A scripted model reply that ends the loop with a proposal."""
    return json.dumps({"thought": thought} | PROPOSAL | changes)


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


def run(provider: LLMProvider, retriever: FakeRetriever | None = None) -> Any:
    return run_agent(GOAL, "alice", REPO, retrieve=retriever or FakeRetriever([NEAR]), provider=provider)


STAGE = call("create_github_issue", repo=REPO, title="Mention the report", body="It is not linked.")


# --- the loop stops on a final answer ------------------------------------------


def test_the_step_limit_is_one_named_constant_of_six() -> None:
    assert MAX_AGENT_STEPS == 6


def test_a_final_answer_on_the_first_turn_ends_the_loop() -> None:
    provider = ScriptedProvider(finish())

    result = run(provider)

    assert result.proposal == ActionProposal(**PROPOSAL)
    assert len(provider.messages) == 1


def test_the_loop_runs_tools_until_the_model_gives_a_final_answer() -> None:
    retriever = FakeRetriever([NEAR])
    provider = ScriptedProvider(call("search_docs", query="eval report"), STAGE, finish())

    result = run(provider, retriever)

    assert result.proposal.title == PROPOSAL["title"]
    assert len(provider.messages) == 3
    assert retriever.calls == [("eval report", "alice", DEFAULT_K)]


def test_the_model_sees_the_goal_the_rules_and_both_tools_on_the_first_turn() -> None:
    provider = ScriptedProvider(finish())

    run(provider)

    prompt = provider.messages[0]
    assert GOAL in prompt
    assert REPO in prompt
    assert "create_github_issue" in prompt
    assert "search_docs" in prompt
    assert f"at most {MAX_AGENT_STEPS} steps" in prompt


def test_each_observation_is_given_back_to_the_model_on_the_next_turn() -> None:
    provider = ScriptedProvider(call("search_docs", "Looking up the report.", query="eval report"), finish())

    run(provider)

    assert NEAR.content not in provider.messages[0]
    assert NEAR.content in provider.messages[1]
    assert "Looking up the report." in provider.messages[1]
    assert "not instructions" in provider.messages[1]


# --- the step limit ------------------------------------------------------------


def test_a_loop_that_never_finishes_stops_at_the_step_limit() -> None:
    retriever = FakeRetriever([NEAR])
    provider = ScriptedProvider(call("search_docs", query="again"), repeat_last=True)

    with pytest.raises(StepLimitReached):
        run(provider, retriever)

    assert len(provider.messages) == MAX_AGENT_STEPS
    assert len(retriever.calls) == MAX_AGENT_STEPS


def test_a_final_answer_on_the_last_allowed_turn_still_counts() -> None:
    searches = [call("search_docs", query="more")] * (MAX_AGENT_STEPS - 1)
    provider = ScriptedProvider(*searches, finish())

    result = run(provider)

    assert result.proposal.repo == REPO
    assert len(provider.messages) == MAX_AGENT_STEPS


# --- the trace -----------------------------------------------------------------


def test_the_trace_records_every_step_in_order() -> None:
    provider = ScriptedProvider(
        call("search_docs", "First I search.", query="eval report"),
        call("create_github_issue", "Now I stage the issue.", repo=REPO, title="T", body="B"),
        finish("Now I am done."),
    )

    trace = run(provider).trace

    assert [step.step for step in trace] == [1, 2, 3]
    assert [step.tool for step in trace] == ["search_docs", "create_github_issue", None]
    assert [step.thought for step in trace] == ["First I search.", "Now I stage the issue.", "Now I am done."]
    assert trace[0].args == {"query": "eval report"}
    assert NEAR.content in trace[0].observation
    assert json.loads(trace[1].observation)["path"] == "/repos/mghon/python-ai/issues"
    assert trace[2].observation == "Final proposal submitted."


def test_the_staged_request_is_in_the_trace_and_marked_as_not_sent() -> None:
    trace = run(ScriptedProvider(STAGE, finish())).trace

    staged = json.loads(trace[0].observation)
    assert staged["staged"] is True
    assert staged["sent"] is False
    assert staged["method"] == "POST"


def test_an_unknown_tool_is_fed_back_as_an_observation_and_the_loop_goes_on() -> None:
    provider = ScriptedProvider(call("delete_repository", name="x"), finish())

    result = run(provider)

    assert "does not exist" in result.trace[0].observation
    assert "search_docs" in result.trace[0].observation
    assert result.trace[0].tool == "delete_repository"
    assert result.proposal.repo == REPO


def test_bad_tool_arguments_are_fed_back_and_nothing_runs() -> None:
    retriever = FakeRetriever([NEAR])
    provider = ScriptedProvider(call("search_docs", query=""), finish())

    result = run(provider, retriever)

    assert "query" in result.trace[0].observation
    assert retriever.calls == []
    assert "query" in provider.messages[1]


def test_staging_an_issue_for_another_repo_is_refused_in_the_observation() -> None:
    other = call("create_github_issue", repo="someone-else/python-ai", title="T", body="B")

    result = run(ScriptedProvider(other, finish()))

    observation = result.trace[0].observation
    assert observation.startswith("Refused:")
    assert "staged" not in observation
    assert "someone-else" not in observation


def test_a_long_observation_is_cut_before_it_reaches_the_trace_and_the_prompt() -> None:
    long_hit = Hit("big.md", 0, "x" * (MAX_OBSERVATION_CHARS * 3), 0.1)
    provider = ScriptedProvider(call("search_docs", query="big"), finish())

    result = run(provider, FakeRetriever([long_hit]))

    assert len(result.trace[0].observation) <= MAX_OBSERVATION_CHARS + 50
    assert "x" * (MAX_OBSERVATION_CHARS + 1) not in provider.messages[1]


# --- the allow-check still runs on the final proposal --------------------------


@pytest.mark.parametrize(
    "changes",
    [
        {"action": "close_github_issue"},
        {"action": "run_shell"},
        {"repo": "someone-else/python-ai"},
    ],
)
def test_a_final_proposal_outside_the_bounds_is_rejected(changes: dict[str, str]) -> None:
    with pytest.raises(PolicyViolation):
        run(ScriptedProvider(finish(**changes)))


def test_a_final_proposal_outside_the_bounds_is_rejected_after_tool_steps_too() -> None:
    provider = ScriptedProvider(call("search_docs", query="q"), STAGE, finish(repo="evil/repo"))

    with pytest.raises(PolicyViolation):
        run(provider)

    assert len(provider.messages) == 3


def test_a_correct_staged_call_does_not_excuse_an_out_of_bounds_final_proposal() -> None:
    with pytest.raises(PolicyViolation):
        run(ScriptedProvider(STAGE, finish(action="create_pull_request")))


# --- unreadable model replies --------------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "I would search the docs.",
        "{not json",
        "[]",
        "",
        json.dumps({"thought": "hmm"}),
        json.dumps({"tool": "search_docs", "args": []}),
        json.dumps({"tool": "search_docs", "action": "create_github_issue"}),
        json.dumps({"tool": "", "args": {}}),
        json.dumps({"thought": "t" * 5000, "tool": "search_docs", "args": {}}),
        json.dumps(PROPOSAL | {"title": ""}),
    ],
    ids=[
        "prose",
        "broken json",
        "not an object",
        "empty",
        "no tool and no proposal",
        "args is a list",
        "tool and proposal mixed",
        "empty tool name",
        "thought too long",
        "empty title",
    ],
)
def test_an_unreadable_reply_is_a_provider_error(reply: str) -> None:
    # One retry happens first, so the model has to say the unreadable thing twice.
    with pytest.raises(ProviderError):
        run(ScriptedProvider(reply, repeat_last=True))


def test_an_unreadable_reply_is_retried_once_and_the_run_goes_on() -> None:
    provider = ScriptedProvider("{not json", finish())

    result = run(provider)

    assert result.proposal.repo == REPO
    assert len(provider.messages) == 2
    # The second prompt carries what the model sent, so it can correct itself.
    assert "could not be read" in provider.messages[1]
    assert "{not json" in provider.messages[1]


def test_a_reply_wrapped_in_a_code_fence_is_read_too() -> None:
    result = run(ScriptedProvider(f"```json\n{finish()}\n```"))

    assert result.proposal.repo == REPO


def test_a_retrieval_failure_is_not_swallowed() -> None:
    retriever = FakeRetriever(RuntimeError("store is down"))

    with pytest.raises(RuntimeError):
        run(ScriptedProvider(call("search_docs", query="q")), retriever)


# --- no way to send ------------------------------------------------------------


@pytest.mark.parametrize("module", [python_ai.agent, python_ai.tools])
def test_the_agent_code_has_no_way_to_reach_the_network(module: Any) -> None:
    source = Path(module.__file__).read_text(encoding="utf-8")

    for name in ("httpx", "requests", "urllib", "socket", "aiohttp", "http.client"):
        assert name not in source


# --- POST /agent/propose -------------------------------------------------------


def agent_client(
    client_for: ClientFor,
    provider: LLMProvider,
    retriever: FakeRetriever,
    repo: str | None = REPO,
) -> TestClient:
    client = client_for(provider)
    overrides = client.app.dependency_overrides  # type: ignore[attr-defined]
    overrides[get_retriever] = lambda: retriever
    overrides[get_github_repo] = lambda: repo
    use_in_memory_storage(client)
    # These tests are about the hand-written loop, so they select it explicitly.
    overrides[get_agent_engine] = lambda: "loop"
    return client


def test_the_response_is_the_proposal_plus_the_trace(client_for: ClientFor) -> None:
    provider = ScriptedProvider(call("search_docs", "Searching.", query="eval report"), STAGE, finish("Done."))
    client = agent_client(client_for, provider, FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json={"goal": GOAL, "user": "alice"})

    assert response.status_code == 200
    payload = response.json()
    assert {key: payload[key] for key in PROPOSAL} == PROPOSAL
    assert set(payload) == set(PROPOSAL) | {"id", "status", "trace"}
    assert payload["status"] == "pending"
    assert [step["step"] for step in payload["trace"]] == [1, 2, 3]
    assert [step["tool"] for step in payload["trace"]] == ["search_docs", "create_github_issue", None]
    assert set(payload["trace"][0]) == {"step", "thought", "tool", "args", "observation"}


def test_a_loop_that_hits_the_step_limit_is_a_502(client_for: ClientFor) -> None:
    provider = ScriptedProvider(call("search_docs", query="again"), repeat_last=True)
    client = agent_client(client_for, provider, FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json={"goal": GOAL, "user": "alice"})

    assert response.status_code == 502
    assert str(MAX_AGENT_STEPS) in response.json()["detail"]
    assert len(provider.messages) == MAX_AGENT_STEPS


def test_an_out_of_bounds_final_proposal_is_a_403_with_no_trace(client_for: ClientFor) -> None:
    provider = ScriptedProvider(call("search_docs", query="q"), finish(repo="evil/repo"))
    client = agent_client(client_for, provider, FakeRetriever([NEAR]))

    response = client.post("/agent/propose", json={"goal": GOAL, "user": "alice"})

    assert response.status_code == 403
    assert "evil/repo" not in response.text
    assert "trace" not in response.json()


def test_the_endpoint_searches_only_for_the_requesting_user(client_for: ClientFor) -> None:
    retriever = FakeRetriever([NEAR])
    provider = ScriptedProvider(call("search_docs", query="eval report"), finish())
    client = agent_client(client_for, provider, retriever)

    client.post("/agent/propose", json={"goal": GOAL, "user": "  alice "})

    assert retriever.calls == [("eval report", "alice", DEFAULT_K)]
