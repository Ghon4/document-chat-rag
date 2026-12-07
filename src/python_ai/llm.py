from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

MAX_REPLY_CHARS = 8000

Source = Literal["llm", "mock"]


class LLMError(Exception):
    """Base class for failures the API reports to the client.

    The message is written for the client, so it must never contain the API key
    or anything the provider sent back.
    """


class ProviderNotConfigured(LLMError):
    """No API key is set."""


class ProviderTimeout(LLMError):
    """The provider did not answer in time."""


class ProviderError(LLMError):
    """The provider failed or returned something unusable."""


class ProviderRateLimited(ProviderError):
    """The provider is rate limiting us. It clears on its own, so the API answers 429."""


class LLMProvider(ABC):
    # Reported to the client in the "source" field of the response.
    source: Source = "llm"

    @abstractmethod
    def complete(self, message: str) -> str:
        """Send one user message to the model and return its text reply."""

    def transcribe(self, clip: bytes, mime: str) -> str:
        """Return what was said in the recording, as plain text.

        A provider that only chats leaves this alone, and the voice endpoint
        answers 502 rather than pretending it heard something.
        """
        raise ProviderError("This provider cannot transcribe audio.")

    @abstractmethod
    def stream(self, message: str) -> Iterator[str]:
        """Send one user message and yield the reply in pieces, in order.

        ProviderNotConfigured is raised by the call itself, before anything is
        sent. Every other failure is raised while the iterator is consumed. A
        failure after the first piece is final: the reply is never restarted.
        """


class _Reply(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_REPLY_CHARS)

    @field_validator("text", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


def validate_reply(text: str) -> str:
    """Return the cleaned reply, or raise ProviderError if it is unusable."""
    try:
        return _Reply(text=text).text
    except ValidationError:
        raise ProviderError("The language model returned an invalid reply.") from None
