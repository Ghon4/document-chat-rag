"""The same propose flow as src/python_ai/agent.py, built as a LangGraph graph.

The graph has three nodes and a small typed state:

    plan -> tool -> plan -> ... -> finalize

- plan asks the model for its next turn and reads it.
- tool runs the tool the model asked for, through the local MCP server.
- finalize runs the allow-check on the final proposal and ends the run.

After plan the graph goes to tool if the model asked for a tool, and to
finalize if it gave a final proposal. After tool it goes back to plan, unless
the step limit is used up, in which case it goes to finalize, which refuses.
Those two choices are plain functions of the state, so the model cannot talk
its way past the limit. Prompt, trace, observations and refusals are the same
as the hand-written loop's, because both use the same helpers.

The tools are not called directly. This module connects to the MCP server as a
client, lists its tools and calls them over that connection.
"""

import asyncio
import logging
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, NoReturn, TypedDict

import mcp_types as types
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters
from mcp.shared.exceptions import MCPError

from python_ai.agent import (
    FINAL_OBSERVATION,
    MAX_AGENT_STEPS,
    AgentResult,
    FinalProposal,
    StepLimitReached,
    ToolCall,
    build_prompt,
    clip,
    complete_turn,
)
from python_ai import observability
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import LLMProvider, ProviderTimeout
from python_ai.mcp_server import (
    DATABASE_UNAVAILABLE,
    MISSING_DATABASE_URL,
    MODEL_TIMEOUT,
    REPO_ENV,
    SERVER_ARGS,
    STORE_ERROR,
    STORE_ERROR_MESSAGE,
    TOOL_FAILED_MESSAGE,
    USER_ENV,
)
from python_ai.policy import check_proposal
from python_ai.schemas import ActionProposal, TraceStep
from python_ai.tools import ToolSpec, signature_from_schema, unknown_tool_message

logger = logging.getLogger(__name__)

# How long one tool call may take before the run gives up on the tool server.
TOOL_TIMEOUT_SECONDS = 60.0

TOOL_SERVER_MESSAGE = "The agent's tool server failed."

# The only settings the tool server needs. The child process starts from a short
# list of safe variables plus these, so nothing else in the API's environment
# (a token, a cloud key) reaches it.
SERVER_ENV_NAMES = (
    "DATABASE_URL",
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_EMBEDDING_MODEL",
    "LLM_TIMEOUT_SECONDS",
)

# (user, repo) -> an MCP client for a tool server scoped to that user and repo.
ClientFactory = Callable[[str, str], Client]


class ToolFailure(Exception):
    """A tool or the tool server failed in a way the model cannot fix."""


class AgentState(TypedDict):
    steps: int  # turns the model has taken so far
    turn: ToolCall | FinalProposal | None  # the model's latest turn
    trace: list[TraceStep]
    proposal: ActionProposal | None  # set by finalize


@dataclass(frozen=True)
class RunContext:
    """What one run needs besides its state. Passed to the nodes through the run's config."""

    goal: str
    repo: str
    provider: LLMProvider
    client: Client
    specs: list[ToolSpec]

    @property
    def tool_names(self) -> list[str]:
        return [spec.name for spec in self.specs]


def _context(config: RunnableConfig) -> RunContext:
    context = config.get("configurable", {}).get("run")
    if not isinstance(context, RunContext):
        raise RuntimeError("the graph was run without a run context")
    return context


# --- nodes -----------------------------------------------------------------------


async def plan(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Ask the model for its next turn."""
    run = _context(config)
    prompt = build_prompt(run.goal, run.repo, run.specs, state["trace"])
    turn = complete_turn(run.provider, prompt)
    return {"steps": state["steps"] + 1, "turn": turn}


async def tool(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """Run the tool the model asked for, through the MCP server, and record the step."""
    run = _context(config)
    call = state["turn"]
    if not isinstance(call, ToolCall):
        raise RuntimeError("the tool node ran without a tool call")
    number = state["steps"]
    logger.info("agent step=%d tool=%s", number, call.tool if call.tool in run.tool_names else "unknown")
    spec = next((item for item in run.specs if item.name == call.tool), None)
    # The span is a sibling of the model call, not its child: model latency and
    # tool latency stay separate numbers in the trace.
    with observability.tool_span(call.tool, spec.description if spec else "", call.args) as span:
        if call.tool not in run.tool_names:
            observation = unknown_tool_message(run.tool_names)
        else:
            try:
                observation = await _call_tool(run.client, call)
            except Exception as exc:
                observability.record_failure(span, exc)
                raise
        observability.set_tool_result(span, observation)
    step = TraceStep(step=number, thought=call.thought, tool=call.tool, args=call.args, observation=observation)
    return {"trace": [*state["trace"], step]}


async def finalize(state: AgentState, config: RunnableConfig) -> dict[str, Any]:
    """End the run: check the final proposal, or refuse if the model never gave one."""
    run = _context(config)
    turn = state["turn"]
    if not isinstance(turn, FinalProposal):
        logger.warning("agent stopped at the step limit steps=%d", MAX_AGENT_STEPS)
        raise StepLimitReached(f"The agent did not finish within {MAX_AGENT_STEPS} steps.")
    proposal = check_proposal(turn, run.repo)
    step = TraceStep(
        step=state["steps"], thought=turn.thought, tool=None, args={}, observation=FINAL_OBSERVATION
    )
    logger.info("agent finished steps=%d", state["steps"])
    return {"proposal": proposal, "trace": [*state["trace"], step]}


# --- the choices between nodes ---------------------------------------------------


def after_plan(state: AgentState) -> Literal["tool", "finalize"]:
    return "finalize" if isinstance(state["turn"], FinalProposal) else "tool"


def after_tool(state: AgentState) -> Literal["plan", "finalize"]:
    return "plan" if state["steps"] < MAX_AGENT_STEPS else "finalize"


def build_graph() -> CompiledStateGraph[AgentState, Any, AgentState, AgentState]:
    """The graph itself. It holds no run's data: that arrives in the state and the config."""
    graph = StateGraph(AgentState)
    graph.add_node("plan", plan)
    graph.add_node("tool", tool)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "plan")
    graph.add_conditional_edges("plan", after_plan, {"tool": "tool", "finalize": "finalize"})
    graph.add_conditional_edges("tool", after_tool, {"plan": "plan", "finalize": "finalize"})
    graph.add_edge("finalize", END)
    return graph.compile()


GRAPH = build_graph()


# --- calling the tools over MCP --------------------------------------------------


async def _call_tool(client: Client, call: ToolCall) -> str:
    try:
        result = await client.call_tool(call.tool, call.args)
    except (MCPError, TimeoutError):
        logger.exception("the tool server did not answer a tool call")
        raise ToolFailure(TOOL_SERVER_MESSAGE) from None
    if result.is_error:
        _raise_failure(result)
    return clip("\n".join(block.text for block in result.content if isinstance(block, types.TextContent)))


def _raise_failure(result: types.CallToolResult) -> NoReturn:
    """Turn an error result back into the exception the caller already knows how to report."""
    detail = result.structured_content or {}
    message = detail.get("message")
    text = message if isinstance(message, str) else TOOL_FAILED_MESSAGE
    code = detail.get("code")
    if code == MISSING_DATABASE_URL:
        raise MissingDatabaseUrl(text)
    if code == DATABASE_UNAVAILABLE:
        raise DatabaseUnavailable(text)
    if code == MODEL_TIMEOUT:
        raise ProviderTimeout(text)
    if code == STORE_ERROR:
        raise DatabaseUnavailable(STORE_ERROR_MESSAGE)
    raise ToolFailure(TOOL_FAILED_MESSAGE)


# --- starting the tool server ----------------------------------------------------


def server_environment(user: str, repo: str, source: Mapping[str, str]) -> dict[str, str]:
    """The extra environment for the tool server: whose documents, which repo, and its few settings."""
    env = {name: source[name] for name in SERVER_ENV_NAMES if name in source}
    return env | {USER_ENV: user, REPO_ENV: repo}


def stdio_client_factory(user: str, repo: str) -> Client:
    """A client that starts the tool server as a child process and talks to it over stdio."""
    server = StdioServerParameters(
        command=sys.executable,
        args=SERVER_ARGS,
        env=server_environment(user, repo, os.environ),
    )
    return Client(server, read_timeout_seconds=TOOL_TIMEOUT_SECONDS)


# --- running ---------------------------------------------------------------------


def run_agent_graph(
    goal: str,
    user: str,
    repo: str,
    *,
    provider: LLMProvider,
    connect: ClientFactory = stdio_client_factory,
) -> AgentResult:
    """Run the graph for one goal, like run_agent does for the loop.

    Raises PolicyViolation if the final proposal is out of bounds,
    StepLimitReached if the model never gives one, and ToolFailure if the tool
    server breaks.
    """
    observability.begin_agent_run(user)
    try:
        return asyncio.run(_run(goal, user, repo, provider, connect))
    finally:
        observability.end_agent_run()


async def _run(goal: str, user: str, repo: str, provider: LLMProvider, connect: ClientFactory) -> AgentResult:
    outcome: AgentResult | None = None
    failure: Exception | None = None
    try:
        async with connect(user, repo) as client:
            try:
                outcome = await _invoke(goal, repo, provider, client)
            except Exception as exc:
                # Held until the tool server has shut down cleanly, then raised as itself.
                failure = exc
    except (MCPError, OSError):
        logger.exception("the tool server could not be started or stopped")
        raise ToolFailure(TOOL_SERVER_MESSAGE) from None
    if failure is not None:
        raise failure
    if outcome is None:
        raise RuntimeError("the graph ended without a result")
    return outcome


async def _invoke(goal: str, repo: str, provider: LLMProvider, client: Client) -> AgentResult:
    listed = await client.list_tools()
    specs = [
        ToolSpec(item.name, item.description or "", signature_from_schema(item.input_schema))
        for item in listed.tools
    ]
    context = RunContext(goal=goal, repo=repo, provider=provider, client=client, specs=specs)
    initial: AgentState = {"steps": 0, "turn": None, "trace": [], "proposal": None}
    final = await GRAPH.ainvoke(
        initial,
        # Two supersteps per turn plus finalize. The step limit stops the run long
        # before this; it only guards against a mistake in the routing above.
        {"configurable": {"run": context}, "recursion_limit": 2 * MAX_AGENT_STEPS + 5},
    )
    proposal = final["proposal"]
    if proposal is None:
        raise RuntimeError("the graph ended without a proposal")
    return AgentResult(proposal=proposal, trace=final["trace"])
