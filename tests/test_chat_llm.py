from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider
from python_ai.llm import (
    MAX_REPLY_CHARS,
    LLMProvider,
    ProviderError,
    ProviderTimeout,
)
from python_ai.main import app

ClientFor = Callable[[LLMProvider], TestClient]


def test_real_reply_is_returned_with_llm_source(client_for: ClientFor) -> None:
    provider = FakeProvider("Paris is the capital of France.")
    client = client_for(provider)

    response = client.post("/chat", json={"message": "  Capital of France? "})

    assert response.status_code == 200
    assert response.json() == {
        "reply": "Paris is the capital of France.",
        "source": "llm",
    }
    assert provider.messages == ["Capital of France?"]


def test_reply_is_trimmed(client_for: ClientFor) -> None:
    client = client_for(FakeProvider("\n  hello  \n"))

    response = client.post("/chat", json={"message": "hi"})

    assert response.json()["reply"] == "hello"


@pytest.mark.parametrize(
    "reply",
    ["", "   ", "\n\t", "x" * (MAX_REPLY_CHARS + 1)],
    ids=["empty", "spaces", "whitespace", "oversized"],
)
def test_invalid_reply_is_rejected_with_502(
    client_for: ClientFor,
    reply: str,
) -> None:
    client = client_for(FakeProvider(reply))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert "invalid" in response.json()["detail"].lower()
    assert "xxxx" not in response.text


def test_reply_of_exactly_the_maximum_length_is_accepted(
    client_for: ClientFor,
) -> None:
    reply = "x" * MAX_REPLY_CHARS
    client = client_for(FakeProvider(reply))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json()["reply"] == reply


def test_provider_error_maps_to_502_with_its_message(client_for: ClientFor) -> None:
    client = client_for(FakeProvider(error=ProviderError("The model is busy.")))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert response.json() == {"detail": "The model is busy."}


def test_provider_timeout_maps_to_504(client_for: ClientFor) -> None:
    client = client_for(FakeProvider(error=ProviderTimeout("The model timed out.")))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 504
    assert response.json() == {"detail": "The model timed out."}


def test_missing_key_returns_503_with_plain_message() -> None:
    """Uses the real provider: no override and no LLM_API_KEY."""
    client = TestClient(app)

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 503
    assert response.json() == {"detail": "The language model is not configured."}


def test_fail_flag_still_returns_500(client_for: ClientFor) -> None:
    provider = FakeProvider()
    client = client_for(provider)

    response = client.post("/chat?fail=true", json={"message": "boom"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Simulated server failure"}
    assert provider.messages == []


def test_fail_flag_wins_over_missing_key() -> None:
    client = TestClient(app)

    response = client.post("/chat?fail=true", json={"message": "boom"})

    assert response.status_code == 500
