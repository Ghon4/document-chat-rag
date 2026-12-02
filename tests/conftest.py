from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from fakes import MockReplyProvider
from python_ai.llm import LLMProvider
from python_ai.main import app, get_provider

LLM_ENV_VARS = (
    "LLM_API_KEY",
    "LLM_BASE_URL",
    "LLM_MODEL",
    "LLM_EMBEDDING_MODEL",
    "LLM_TIMEOUT_SECONDS",
    "GITHUB_REPO",
    "GITHUB_TOKEN",
    "AGENT_ENGINE",
)


@pytest.fixture(autouse=True)
def clean_llm_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep a developer's real settings out of the tests."""
    for name in LLM_ENV_VARS:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def block_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail loudly if a test tries to open a real connection."""

    def refuse(*args: object, **kwargs: object) -> httpx.Response:
        raise RuntimeError("network access is not allowed in tests")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", refuse)


@pytest.fixture
def client_for() -> Iterator[Callable[[LLMProvider], TestClient]]:
    """Build a client whose /chat endpoint uses the given provider."""

    def build(provider: LLMProvider) -> TestClient:
        app.dependency_overrides[get_provider] = lambda: provider
        return TestClient(app)

    yield build
    app.dependency_overrides.clear()


@pytest.fixture
def client(
    client_for: Callable[[LLMProvider], TestClient],
) -> TestClient:
    """Client backed by a provider that answers like the old mock reply."""
    return client_for(MockReplyProvider())
