import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import psycopg
import pytest
from mcp.client.client import Client
from mcp.server.lowlevel import Server
from mcp_types import CallToolResult, TextContent, Tool

import python_ai.mcp_server
from python_ai.agent_graph import stdio_client_factory
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import ProviderTimeout
from python_ai.mcp_server import (
    DATABASE_UNAVAILABLE,
    MISSING_DATABASE_URL,
    MODEL_TIMEOUT,
    SERVER_ARGS,
    STORE_ERROR,
    TOOL_FAILED,
    build_server,
)
from python_ai.search import DEFAULT_K, Hit

REPO = "mghon/python-ai"
NEAR = Hit("readme-notes.md", 2, "The eval report lives in docs/quality.", 0.30)
FAR = Hit("other.md", 0, "Nothing to do with it.", 0.95)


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


def server_for(retriever: FakeRetriever | None = None, user: str = "alice") -> Server[Any]:
    return build_server(user=user, repo=REPO, retrieve=retriever or FakeRetriever([NEAR]))


def list_tools(server: Server[Any]) -> list[Tool]:
    async def go() -> list[Tool]:
        async with Client(server) as client:
            return (await client.list_tools()).tools

    return asyncio.run(go())


def call_tool(server: Server[Any], name: str, arguments: dict[str, Any]) -> CallToolResult:
    async def go() -> CallToolResult:
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(go())


def text_of(result: CallToolResult) -> str:
    assert len(result.content) == 1
    block = result.content[0]
    assert isinstance(block, TextContent)
    return block.text


# --- what the server offers ------------------------------------------------------


def test_the_server_offers_exactly_the_two_tools() -> None:
    tools = list_tools(server_for())

    assert sorted(tool.name for tool in tools) == ["create_github_issue", "search_docs"]
    assert all(tool.description for tool in tools)


def test_the_tool_schemas_come_from_the_argument_models() -> None:
    by_name = {tool.name: tool.input_schema for tool in list_tools(server_for())}

    assert set(by_name["search_docs"]["properties"]) == {"query"}
    assert set(by_name["create_github_issue"]["properties"]) == {"repo", "title", "body"}
    assert by_name["search_docs"]["additionalProperties"] is False
    assert by_name["create_github_issue"]["additionalProperties"] is False


def test_the_model_cannot_name_the_user_in_any_tool() -> None:
    for tool in list_tools(server_for()):
        assert "user" not in tool.input_schema["properties"]


# --- search_docs -----------------------------------------------------------------


def test_search_docs_returns_the_closest_excerpts_for_the_servers_user() -> None:
    retriever = FakeRetriever([NEAR, FAR])

    result = call_tool(server_for(retriever, user="alice"), "search_docs", {"query": "eval report"})

    assert result.is_error is False
    assert NEAR.content in text_of(result)
    assert FAR.content not in text_of(result)
    assert retriever.calls == [("eval report", "alice", DEFAULT_K)]


def test_search_docs_says_so_when_nothing_is_relevant() -> None:
    result = call_tool(server_for(FakeRetriever([FAR])), "search_docs", {"query": "q"})

    assert text_of(result) == "No relevant excerpts found."


def test_a_user_argument_is_refused_and_nothing_is_searched() -> None:
    retriever = FakeRetriever([NEAR])

    result = call_tool(server_for(retriever, user="alice"), "search_docs", {"query": "q", "user": "bob"})

    assert text_of(result).startswith("Error: Invalid arguments.")
    assert "bob" not in text_of(result)
    assert retriever.calls == []


@pytest.mark.parametrize(
    "arguments",
    [{}, {"query": ""}, {"query": "   "}, {"query": "q" * 501}, {"query": 7}, {"query": None}, {"query": "q", "k": 99}],
    ids=["missing", "empty", "blank", "too long", "number", "null", "extra field"],
)
def test_search_docs_validates_its_arguments(arguments: dict[str, Any]) -> None:
    retriever = FakeRetriever([NEAR])

    result = call_tool(server_for(retriever), "search_docs", arguments)

    assert result.is_error is False
    assert text_of(result).startswith("Error: Invalid arguments.")
    assert retriever.calls == []


# --- create_github_issue: staged only --------------------------------------------


def test_create_github_issue_only_stages_the_call() -> None:
    arguments = {"repo": REPO, "title": "Mention the report", "body": "It is not linked."}

    result = call_tool(server_for(), "create_github_issue", arguments)

    staged = json.loads(text_of(result))
    assert staged == {
        "staged": True,
        "sent": False,
        "method": "POST",
        "path": "/repos/mghon/python-ai/issues",
        "json": {"title": "Mention the report", "body": "It is not linked."},
    }


def test_create_github_issue_refuses_another_repo() -> None:
    arguments = {"repo": "someone-else/python-ai", "title": "T", "body": "B"}

    result = call_tool(server_for(), "create_github_issue", arguments)

    assert text_of(result).startswith("Refused:")
    assert "staged" not in text_of(result)
    assert "someone-else" not in text_of(result)


@pytest.mark.parametrize(
    "arguments",
    [
        {},
        {"repo": REPO, "title": "T"},
        {"repo": REPO, "body": "B"},
        {"repo": REPO, "title": "", "body": "B"},
        {"repo": REPO, "title": "t" * 257, "body": "B"},
        {"repo": REPO, "title": "T", "body": "b" * 10001},
        {"repo": REPO, "title": "T", "body": "B", "labels": ["bug"]},
        {"repo": 1, "title": "T", "body": "B"},
    ],
    ids=["empty", "no body", "no title", "empty title", "long title", "long body", "extra field", "repo number"],
)
def test_create_github_issue_validates_its_arguments(arguments: dict[str, Any]) -> None:
    result = call_tool(server_for(), "create_github_issue", arguments)

    assert text_of(result).startswith("Error: Invalid arguments.")
    assert "staged" not in text_of(result)


def test_an_unknown_tool_is_reported_and_nothing_runs() -> None:
    retriever = FakeRetriever([NEAR])

    result = call_tool(server_for(retriever), "delete_repository", {"name": "x"})

    assert "does not exist" in text_of(result)
    assert "search_docs" in text_of(result)
    assert retriever.calls == []


# --- failures --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (MissingDatabaseUrl("DATABASE_URL is not set. Add it to .env."), MISSING_DATABASE_URL),
        (DatabaseUnavailable("Could not connect to the database."), DATABASE_UNAVAILABLE),
        (ProviderTimeout("The language model took too long to answer."), MODEL_TIMEOUT),
    ],
)
def test_a_known_failure_comes_back_as_an_error_result_with_a_code(error: Exception, code: str) -> None:
    result = call_tool(server_for(FakeRetriever(error)), "search_docs", {"query": "q"})

    assert result.is_error is True
    assert result.structured_content == {"code": code, "message": str(error)}


def test_a_database_error_does_not_leak_its_message() -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')

    result = call_tool(server_for(FakeRetriever(error)), "search_docs", {"query": "q"})

    assert result.is_error is True
    assert result.structured_content is not None
    assert result.structured_content["code"] == STORE_ERROR
    assert "db.example" not in str(result.structured_content)
    assert "db.example" not in text_of(result)


def test_an_unexpected_failure_is_a_generic_error_result() -> None:
    result = call_tool(server_for(FakeRetriever(RuntimeError("secret detail"))), "search_docs", {"query": "q"})

    assert result.is_error is True
    assert result.structured_content is not None
    assert result.structured_content["code"] == TOOL_FAILED
    assert "secret detail" not in str(result.structured_content)
    assert "secret detail" not in text_of(result)


# --- no way to send --------------------------------------------------------------


def test_the_server_code_has_no_way_to_reach_the_network() -> None:
    source = Path(python_ai.mcp_server.__file__).read_text(encoding="utf-8")

    for name in ("httpx", "requests", "urllib", "socket", "aiohttp", "http.client"):
        assert name not in source


# --- the real thing: a child process over stdio ---------------------------------


def test_the_stdio_server_lists_and_stages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    arguments = {"repo": REPO, "title": "Mention the report", "body": "It is not linked."}

    async def go() -> tuple[list[str], CallToolResult, CallToolResult]:
        async with stdio_client_factory("alice", REPO) as client:
            names = [tool.name for tool in (await client.list_tools()).tools]
            staged = await client.call_tool("create_github_issue", arguments)
            refused = await client.call_tool("create_github_issue", arguments | {"repo": "evil/repo"})
            return names, staged, refused

    names, staged, refused = asyncio.run(go())

    assert sorted(names) == ["create_github_issue", "search_docs"]
    assert json.loads(text_of(staged))["sent"] is False
    assert text_of(refused).startswith("Refused:")


def test_the_stdio_server_validates_arguments_and_reports_a_missing_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)

    async def go() -> tuple[CallToolResult, CallToolResult]:
        async with stdio_client_factory("alice", REPO) as client:
            invalid = await client.call_tool("search_docs", {"query": ""})
            valid = await client.call_tool("search_docs", {"query": "eval report"})
            return invalid, valid

    invalid, valid = asyncio.run(go())

    assert text_of(invalid).startswith("Error: Invalid arguments.")
    assert valid.is_error is True
    assert valid.structured_content is not None
    assert valid.structured_content["code"] == MISSING_DATABASE_URL


def test_the_stdio_server_will_not_start_without_a_user() -> None:
    # Only what Python itself needs to start, and no AGENT_USER.
    base = {name: os.environ[name] for name in ("SYSTEMROOT", "PATH") if name in os.environ}
    done = subprocess.run(
        [sys.executable, *SERVER_ARGS],
        env=base | {"AGENT_REPO": REPO},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert done.returncode != 0
    assert "AGENT_USER" in done.stderr
