"""A local MCP server that offers the agent's two tools over stdio.

MCP (Model Context Protocol) is a standard way for a program to list and call
tools that live in another process. Here the other process is this module, run
as a child of the API. It offers the same two tools as src/python_ai/tools.py:
search_docs, which only reads, and create_github_issue, which only stages.
Nothing is sent anywhere, and nothing in this module could send it.

Two things are fixed when the server starts, never by the model: whose
documents search_docs may read, and the one repo an issue may be staged for.
They come from the environment of the child process, so no tool takes a user as
an argument.

Arguments are checked by the same Pydantic models the hand-written loop uses.
Wrong arguments and refused calls come back as ordinary text for the model.
A real failure comes back as an error result with a short code, so the caller
can tell it apart and map it to the right status.
"""

import asyncio
import logging
import os
import sys
from typing import Any

import mcp_types as types
import psycopg
from mcp.server.context import ServerRequestContext
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import ProviderTimeout
from python_ai.retrieval import Retriever, retrieve_from_database
from python_ai.tools import build_tools, call_tool

logger = logging.getLogger(__name__)

SERVER_NAME = "python-ai-agent-tools"

# How to start the server: python followed by these. It is not run with -m because
# importing the package already imports this module, and Python warns about that.
SERVER_ARGS = ["-c", "from python_ai.mcp_server import main; main()"]

# The environment variables the API sets for the child process.
USER_ENV = "AGENT_USER"
REPO_ENV = "AGENT_REPO"

# Codes for a real failure, in the error result's structured content.
MISSING_DATABASE_URL = "missing_database_url"
DATABASE_UNAVAILABLE = "database_unavailable"
MODEL_TIMEOUT = "model_timeout"
STORE_ERROR = "store_error"
TOOL_FAILED = "tool_failed"

STORE_ERROR_MESSAGE = "The document store could not be queried."
TOOL_FAILED_MESSAGE = "The tool failed."


def build_server(*, user: str, repo: str, retrieve: Retriever) -> Server[Any]:
    """The tool server for one user and one repo, searching with the given retriever."""
    tools = build_tools(user=user, repo=repo, retrieve=retrieve)

    async def on_list_tools(
        ctx: ServerRequestContext[Any],
        params: types.PaginatedRequestParams | None,
    ) -> types.ListToolsResult:
        return types.ListToolsResult(
            tools=[
                types.Tool(
                    name=tool.name,
                    description=tool.description,
                    input_schema=tool.args_model.model_json_schema(),
                )
                for tool in tools.values()
            ]
        )

    async def on_call_tool(
        ctx: ServerRequestContext[Any],
        params: types.CallToolRequestParams,
    ) -> types.CallToolResult:
        try:
            text = call_tool(tools, params.name, params.arguments or {})
        except MissingDatabaseUrl as exc:
            return _failure(MISSING_DATABASE_URL, str(exc))
        except DatabaseUnavailable as exc:
            return _failure(DATABASE_UNAVAILABLE, str(exc))
        except ProviderTimeout as exc:
            return _failure(MODEL_TIMEOUT, str(exc))
        except psycopg.Error:
            # The driver's message can name the host, so it stays in the log only.
            logger.exception("a tool failed while querying the document store")
            return _failure(STORE_ERROR, STORE_ERROR_MESSAGE)
        except Exception:
            logger.exception("a tool failed")
            return _failure(TOOL_FAILED, TOOL_FAILED_MESSAGE)
        return types.CallToolResult(content=[types.TextContent(text=text)])

    return Server(SERVER_NAME, on_list_tools=on_list_tools, on_call_tool=on_call_tool)


def _failure(code: str, message: str) -> types.CallToolResult:
    return types.CallToolResult(
        content=[types.TextContent(text=message)],
        structured_content={"code": code, "message": message},
        is_error=True,
    )


async def _serve(server: Server[Any]) -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def main() -> None:
    """Serve the tools over stdio. Standard output is the protocol, so logs go to standard error."""
    logging.basicConfig(level=logging.INFO, stream=sys.stderr)
    user = (os.environ.get(USER_ENV) or "").strip()
    repo = (os.environ.get(REPO_ENV) or "").strip()
    if not user or not repo:
        sys.exit(f"{USER_ENV} and {REPO_ENV} must both be set: they say whose documents and which repo.")
    server = build_server(user=user, repo=repo, retrieve=retrieve_from_database)
    asyncio.run(_serve(server))