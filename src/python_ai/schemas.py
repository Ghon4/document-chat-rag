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
