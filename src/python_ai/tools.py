"""The two tools the agent loop can call.

A tool has a name, a description for the model, a Pydantic model that checks its
arguments, and a function that runs. Arguments from the model are never trusted:
they are validated before anything runs.

Neither tool can change anything outside this process. search_docs only reads
the requesting user's own chunks. create_github_issue only builds the exact call
that would create the issue and hands it back as text. It is staged, never
sent, and no code in this module could send it.
"""

import json
import logging
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from python_ai.ask import MAX_DISTANCE
from python_ai.policy import PolicyViolation, check_repo
from python_ai.retrieval import Retriever
from python_ai.schemas import MAX_ISSUE_BODY_CHARS, MAX_REPO_CHARS, MAX_TITLE_CHARS
from python_ai.search import DEFAULT_K

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 500
MAX_ARGUMENT_ERROR_CHARS = 300

NO_EXCERPTS = "No relevant excerpts found."


class ToolArgumentError(Exception):
    """The model's arguments did not fit the tool.

    The message names the fields that are wrong and why. It never repeats the
    values the model sent.
    """


class _Args(BaseModel):
    # Unknown arguments are refused, and text is trimmed before its length is checked.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SearchDocsArgs(_Args):
    query: str = Field(..., min_length=1, max_length=MAX_QUERY_CHARS)


class CreateIssueArgs(_Args):
    repo: str = Field(..., max_length=MAX_REPO_CHARS)
    title: str = Field(..., min_length=1, max_length=MAX_TITLE_CHARS)
    body: str = Field(..., min_length=1, max_length=MAX_ISSUE_BODY_CHARS)


@dataclass(frozen=True)
class ToolSpec:
    """What the model is told about a tool: its name, what it does and its arguments."""

    name: str
    description: str
    signature: str


def signature_from_schema(schema: Mapping[str, Any]) -> str:
    """Arguments as they appear in the prompt, e.g. "query: string", from a JSON schema."""
    properties: Mapping[str, Mapping[str, Any]] = schema.get("properties", {})
    return ", ".join(f"{name}: {prop.get('type', 'string')}" for name, prop in properties.items())


@dataclass(frozen=True)
class Tool[A: BaseModel]:
    name: str
    description: str
    args_model: type[A]
    run: Callable[[A], str]

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, signature_from_schema(self.args_model.model_json_schema()))

    def call(self, raw_args: dict[str, Any]) -> str:
        """Validate the arguments, run the tool and return its observation as text."""
        try:
            args = self.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolArgumentError(_describe(exc)) from None
        return self.run(args)


def unknown_tool_message(names: Iterable[str]) -> str:
    return f"That tool does not exist. Available tools: {', '.join(names)}."


def call_tool(tools: Mapping[str, Tool[Any]], name: str, raw_args: dict[str, Any]) -> str:
    """Run one tool call and return what to tell the model.

    A tool that does not exist, arguments that do not fit and a refused call all
    become text for the model rather than errors. Anything else is a real
    failure and is raised.
    """
    tool = tools.get(name)
    if tool is None:
        return unknown_tool_message(tools)
    try:
        return tool.call(raw_args)
    except ToolArgumentError as exc:
        return f"Error: {exc}"
    except PolicyViolation as exc:
        return f"Refused: {exc}"


def _describe(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in item['loc']) or 'arguments'}: {item['msg']}"
        for item in error.errors(include_input=False, include_url=False, include_context=False)
    ]
    return ("Invalid arguments. " + "; ".join(problems))[:MAX_ARGUMENT_ERROR_CHARS]


def stage_issue_request(repo: str, title: str, body: str) -> dict[str, Any]:
    """The exact GitHub API call that would create the issue. It is only described."""
    return {
        "staged": True,
        "sent": False,
        "method": "POST",
        "path": f"/repos/{repo}/issues",
        "json": {"title": title, "body": body},
    }


def build_tools(*, user: str, repo: str, retrieve: Retriever) -> dict[str, Tool[Any]]:
    """The tools for one run: searches are scoped to the user, staging to the one repo."""

    def search_docs(args: SearchDocsArgs) -> str:
        hits = [hit for hit in retrieve(args.query, user, DEFAULT_K) if hit.distance <= MAX_DISTANCE]
        if not hits:
            return NO_EXCERPTS
        return "\n\n".join(
            f"[{number}] {hit.source}, chunk {hit.chunk_index}\n{hit.content}"
            for number, hit in enumerate(hits, start=1)
        )

    def create_github_issue(args: CreateIssueArgs) -> str:
        check_repo(args.repo, repo)
        logger.info("agent staged an issue")
        return json.dumps(stage_issue_request(args.repo, args.title, args.body))

    tools: list[Tool[Any]] = [
        Tool(
            name="search_docs",
            description="Search the user's own documents and return the closest excerpts.",
            args_model=SearchDocsArgs,
            run=search_docs,
        ),
        Tool(
            name="create_github_issue",
            description=(
                "Stage the issue as the exact API call that would create it. "
                "Nothing is sent: a person has to approve it later."
            ),
            args_model=CreateIssueArgs,
            run=create_github_issue,
        ),
    ]
    return {tool.name: tool for tool in tools}
