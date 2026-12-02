import json
from typing import Any

import pytest

from python_ai.ask import MAX_DISTANCE
from python_ai.policy import PolicyViolation
from python_ai.search import DEFAULT_K, Hit
from python_ai.tools import MAX_QUERY_CHARS, Tool, ToolArgumentError, build_tools

REPO = "mghon/python-ai"

NEAR = Hit("readme-notes.md", 2, "The eval report lives in docs/quality.", 0.30)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", MAX_DISTANCE + 0.01)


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


def tools_for(retriever: FakeRetriever | None = None) -> dict[str, Tool[Any]]:
    return build_tools(user="alice", repo=REPO, retrieve=retriever or FakeRetriever([NEAR]))


ISSUE_ARGS = {"repo": REPO, "title": "Mention the eval report", "body": "The README does not link it."}


# --- the registry --------------------------------------------------------------


def test_there_are_exactly_two_tools() -> None:
    assert set(tools_for()) == {"search_docs", "create_github_issue"}


def test_every_tool_is_described_for_the_model() -> None:
    for name, tool in tools_for().items():
        assert tool.name == name
        assert tool.description


# --- search_docs ---------------------------------------------------------------


def test_search_docs_returns_numbered_excerpts_with_their_source() -> None:
    observation = tools_for()["search_docs"].call({"query": "eval report"})

    assert "[1] readme-notes.md, chunk 2" in observation
    assert NEAR.content in observation


def test_search_docs_searches_for_the_requesting_user() -> None:
    retriever = FakeRetriever([NEAR])

    tools_for(retriever)["search_docs"].call({"query": "eval report"})

    assert retriever.calls == [("eval report", "alice", DEFAULT_K)]


def test_search_docs_leaves_out_chunks_over_the_distance_threshold() -> None:
    observation = tools_for(FakeRetriever([NEAR, FAR]))["search_docs"].call({"query": "q"})

    assert NEAR.content in observation
    assert FAR.content not in observation


def test_search_docs_says_so_when_nothing_close_is_found() -> None:
    observation = tools_for(FakeRetriever([FAR]))["search_docs"].call({"query": "q"})

    assert observation == "No relevant excerpts found."


def test_search_docs_lets_a_retrieval_failure_through() -> None:
    boom = RuntimeError("store is down")

    with pytest.raises(RuntimeError):
        tools_for(FakeRetriever(boom))["search_docs"].call({"query": "q"})


# --- create_github_issue: staged only ------------------------------------------


def test_create_github_issue_returns_the_exact_request_without_sending_it() -> None:
    observation = tools_for()["create_github_issue"].call(ISSUE_ARGS)

    assert json.loads(observation) == {
        "staged": True,
        "sent": False,
        "method": "POST",
        "path": "/repos/mghon/python-ai/issues",
        "json": {"title": "Mention the eval report", "body": "The README does not link it."},
    }


@pytest.mark.parametrize(
    "repo",
    ["someone-else/python-ai", "mghon/python-ai/../other", "MGHON/python-ai", ""],
)
def test_create_github_issue_refuses_any_other_repo(repo: str) -> None:
    with pytest.raises(PolicyViolation, match="repo"):
        tools_for()["create_github_issue"].call(ISSUE_ARGS | {"repo": repo})


# --- argument validation -------------------------------------------------------


@pytest.mark.parametrize(
    "args",
    [
        {},
        {"query": ""},
        {"query": "   "},
        {"query": 5},
        {"query": None},
        {"query": "q" * (MAX_QUERY_CHARS + 1)},
        {"query": "q", "k": 50},
    ],
    ids=["missing", "empty", "blank", "number", "null", "too long", "extra argument"],
)
def test_search_docs_rejects_bad_arguments_before_searching(args: dict[str, Any]) -> None:
    retriever = FakeRetriever([NEAR])

    with pytest.raises(ToolArgumentError):
        tools_for(retriever)["search_docs"].call(args)

    assert retriever.calls == []


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "t" * 257},
        {"title": 7},
        {"body": " "},
        {"body": "b" * 10001},
        {"repo": 1},
        {"labels": ["bug"]},
        {"assignees": ["someone"]},
    ],
    ids=[
        "empty title",
        "blank title",
        "title too long",
        "title is a number",
        "blank body",
        "body too long",
        "repo is a number",
        "extra labels",
        "extra assignees",
    ],
)
def test_create_github_issue_rejects_bad_arguments(changes: dict[str, Any]) -> None:
    with pytest.raises(ToolArgumentError):
        tools_for()["create_github_issue"].call(ISSUE_ARGS | changes)


@pytest.mark.parametrize("missing", ["repo", "title", "body"])
def test_create_github_issue_needs_every_argument(missing: str) -> None:
    args = {key: value for key, value in ISSUE_ARGS.items() if key != missing}

    with pytest.raises(ToolArgumentError, match=missing):
        tools_for()["create_github_issue"].call(args)


def test_the_argument_error_names_the_field_but_not_the_value() -> None:
    secret = "s3cret-" + "x" * MAX_QUERY_CHARS

    with pytest.raises(ToolArgumentError) as caught:
        tools_for()["search_docs"].call({"query": secret})

    assert "query" in str(caught.value)
    assert "s3cret" not in str(caught.value)
