from python_ai.chat import build_mock_reply
from python_ai.llm import LLMProvider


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


class MockReplyProvider(LLMProvider):
    """Answers with the old deterministic mock text and reports it as "mock"."""

    source = "mock"

    def complete(self, message: str) -> str:
        return build_mock_reply(message)
