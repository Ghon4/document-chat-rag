from collections.abc import Iterator

from python_ai.chat import build_mock_reply
from python_ai.llm import LLMProvider, ProviderNotConfigured


class FakeProvider(LLMProvider):
    """In-memory provider for tests. Never touches the network."""

    def __init__(
        self,
        reply: str = "fake reply",
        *,
        error: Exception | None = None,
    ) -> None:
        self.reply = reply
        self.error = error
        self.messages: list[str] = []

    def complete(self, message: str) -> str:
        self.messages.append(message)
        if self.error is not None:
            raise self.error
        return self.reply

    def stream(self, message: str) -> Iterator[str]:
        yield self.complete(message)


class ScriptedProvider(LLMProvider):
    """Answers each call with the next scripted reply. Never touches the network.

    Calling it more often than the script allows fails the test, unless
    repeat_last is set, which answers every extra call with the last reply.
    """

    def __init__(self, *replies: str, repeat_last: bool = False) -> None:
        self.replies = list(replies)
        self.repeat_last = repeat_last
        self.messages: list[str] = []

    def complete(self, message: str) -> str:
        self.messages.append(message)
        index = len(self.messages) - 1
        if index < len(self.replies):
            return self.replies[index]
        if self.repeat_last and self.replies:
            return self.replies[-1]
        raise AssertionError("the scripted model was called more often than scripted")

    def stream(self, message: str) -> Iterator[str]:
        yield self.complete(message)


class MockReplyProvider(LLMProvider):
    """Answers with the old deterministic mock text and reports it as "mock"."""

    source = "mock"

    def complete(self, message: str) -> str:
        return build_mock_reply(message)

    def stream(self, message: str) -> Iterator[str]:
        yield build_mock_reply(message)


class FakeStreamProvider(LLMProvider):
    """Streams the given pieces in order. Never touches the network.

    An exception in the list is raised at that point in the stream, so a test
    can fail the provider after any number of deltas.
    """

    def __init__(
        self,
        *pieces: str | Exception,
        not_configured: bool = False,
    ) -> None:
        self.pieces = list(pieces)
        self.not_configured = not_configured
        self.messages: list[str] = []

    def complete(self, message: str) -> str:
        return "".join(piece for piece in self.pieces if isinstance(piece, str))

    def stream(self, message: str) -> Iterator[str]:
        self.messages.append(message)
        if self.not_configured:
            raise ProviderNotConfigured("The language model is not configured.")
        return self._pieces()

    def _pieces(self) -> Iterator[str]:
        for piece in self.pieces:
            if isinstance(piece, Exception):
                raise piece
            yield piece
