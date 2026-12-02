from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from python_ai.llm import Source
from python_ai.search import DEFAULT_K, MAX_K


class ChatRequest(BaseModel):
    message: str = Field(..., max_length=2000)

    @field_validator("message")
    @classmethod
    def message_must_not_be_blank(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("message must not be blank")
        return stripped


class ChatResponse(BaseModel):
    reply: str
    source: Source


MAX_QUESTION_CHARS = 2000
MAX_USER_CHARS = 100


def _not_blank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("must not be blank")
    return stripped


class AskRequest(BaseModel):
    question: str = Field(..., max_length=MAX_QUESTION_CHARS)
    user: str = Field(..., max_length=MAX_USER_CHARS)
    k: int = Field(DEFAULT_K, ge=1, le=MAX_K)

    @field_validator("question", "user")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        return _not_blank(value)


class Citation(BaseModel):
    """One stored chunk an answer was built from."""

    source: str
    chunk_index: int
    distance: float
    content: str


class AskResponse(BaseModel):
    answer: str
    sources: list[Citation]
    grounded: bool


class DocumentsQuery(BaseModel):
    user: str = Field(..., max_length=MAX_USER_CHARS)

    @field_validator("user")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        return _not_blank(value)


class DocumentInfo(BaseModel):
    """One ingested file and how many chunks it was split into."""

    source: str
    chunks: int


class DocumentsResponse(BaseModel):
    documents: list[DocumentInfo]


# --- agent proposals -----------------------------------------------------------

MAX_GOAL_CHARS = 2000
MAX_TITLE_CHARS = 256  # GitHub's own limit for an issue title
MAX_ISSUE_BODY_CHARS = 10000
MAX_RATIONALE_CHARS = 1000
MAX_ACTION_CHARS = 100
MAX_REPO_CHARS = 200

# The only action the agent may ever propose. Widening this is a code change.
ActionName = Literal["create_github_issue"]


class ProposeRequest(BaseModel):
    goal: str = Field(..., max_length=MAX_GOAL_CHARS)
    user: str = Field(..., max_length=MAX_USER_CHARS)

    @field_validator("goal", "user")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        return _not_blank(value)


class ProposalDraft(BaseModel):
    """What the model wrote. Nothing here is trusted until the allow-check passes.

    Action and repo are plain strings on purpose, and are not trimmed, so the
    allow-check sees exactly what the model produced.
    """

    action: str = Field(..., max_length=MAX_ACTION_CHARS)
    repo: str = Field(..., max_length=MAX_REPO_CHARS)
    title: str = Field(..., max_length=MAX_TITLE_CHARS)
    body: str = Field(..., max_length=MAX_ISSUE_BODY_CHARS)
    rationale: str = Field(..., max_length=MAX_RATIONALE_CHARS)

    @field_validator("title", "body", "rationale")
    @classmethod
    def must_not_be_blank(cls, value: str) -> str:
        return _not_blank(value)


class ActionProposal(BaseModel):
    """A draft that passed the allow-check. This is what the API returns."""

    action: ActionName
    repo: str
    title: str
    body: str
    rationale: str


# Where a stored proposal stands. See policy.py for the moves that are allowed.
ProposalStatus = Literal["pending", "approved", "rejected", "executed"]


class TraceStep(BaseModel):
    """One turn of the agent loop. The final turn has no tool."""

    step: int
    thought: str
    tool: str | None
    args: dict[str, Any]
    observation: str


class ProposalResponse(ActionProposal):
    """What /agent/propose returns: the checked proposal and how the agent got there."""

    trace: list[TraceStep]
