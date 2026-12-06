import json
import logging
from collections.abc import Callable
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from python_ai.llm import (
    MAX_REPLY_CHARS,
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.providers.gemini import GeminiProvider
from python_ai.settings import Settings

KEY = "test-secret-key"
BODY_MARKER = "raw-provider-output-marker"

SETTINGS = Settings(
    api_key=KEY,
    base_url="https://llm.example/v1/",
    model="test-model",
    timeout_seconds=5.0,
)


def completion(
    text: object = "Hello from the model",
    usage: dict[str, int] | None = None,
) -> httpx.Response:
    payload: dict[str, object] = {"choices": [{"message": {"content": text}}]}
    if usage is not None:
        payload["usage"] = usage
    return httpx.Response(200, json=payload)


def error_response(status: int, **headers: str) -> httpx.Response:
    return httpx.Response(status, json={"error": BODY_MARKER}, headers=headers)


class Script:
    """Mock transport handler that plays back a fixed list of outcomes."""

    def __init__(self, *outcomes: httpx.Response | Exception) -> None:
        self.outcomes = list(outcomes)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def build(
    script: Script,
    settings: Settings = SETTINGS,
) -> tuple[GeminiProvider, list[float]]:
    sleeps: list[float] = []
    provider = GeminiProvider(
        settings,
        transport=httpx.MockTransport(script),
        sleep=sleeps.append,
        jitter=lambda: 0.0,
    )
    return provider, sleeps


# --- request shape and success -------------------------------------------------


def test_success_returns_text_and_sends_expected_request() -> None:
    script = Script(completion("  Hi there  "))
    provider, sleeps = build(script)

    assert provider.complete("Say hi") == "  Hi there  "

    assert sleeps == []
    assert len(script.requests) == 1
    request = script.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://llm.example/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Say hi"}],
        "temperature": 0.0,
    }


def test_missing_key_raises_before_any_request() -> None:
    script = Script()
    provider, _ = build(script, replace(SETTINGS, api_key=None))

    with pytest.raises(ProviderNotConfigured):
        provider.complete("hi")

    assert script.requests == []


# --- retries -------------------------------------------------------------------


def test_timeout_then_success_is_retried() -> None:
    script = Script(httpx.ReadTimeout("slow"), completion("second try"))
    provider, sleeps = build(script)

    assert provider.complete("hi") == "second try"

    assert len(script.requests) == 2
    assert len(sleeps) == 1


def test_connection_error_then_success_is_retried() -> None:
    script = Script(httpx.ConnectError("refused"), completion("back again"))
    provider, _ = build(script)

    assert provider.complete("hi") == "back again"
    assert len(script.requests) == 2


def test_server_error_then_success_is_retried() -> None:
    script = Script(error_response(503), completion("recovered"))
    provider, _ = build(script)

    assert provider.complete("hi") == "recovered"
    assert len(script.requests) == 2


def test_503_is_retried_twice_with_backoff_and_keeps_the_timeout() -> None:
    settings = replace(SETTINGS, timeout_seconds=20.0)
    script = Script(error_response(503), error_response(503), error_response(503))
    provider, sleeps = build(script, settings)

    with pytest.raises(ProviderError) as info:
        provider.complete("hi")

    assert len(script.requests) == 3  # first try plus two retries
    assert len(sleeps) == 2
    assert sleeps[0] > 0
    assert sleeps[1] == pytest.approx(sleeps[0] * 2)
    assert "temporarily unavailable" in str(info.value).lower()
    for request in script.requests:
        assert request.extensions["timeout"]["read"] == 20.0


def test_429_with_retry_after_waits_then_succeeds() -> None:
    script = Script(error_response(429, **{"Retry-After": "3"}), completion("ok"))
    provider, sleeps = build(script)

    assert provider.complete("hi") == "ok"

    assert len(script.requests) == 2
    assert len(sleeps) == 1
    assert sleeps[0] >= 3


def test_retry_after_longer_than_the_time_limit_gives_up_without_waiting() -> None:
    script = Script(error_response(429, **{"Retry-After": "3600"}), completion("late"))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError):
        provider.complete("hi")

    assert len(script.requests) == 1
    assert sleeps == []


def test_429_on_every_attempt_gives_clean_error() -> None:
    script = Script(error_response(429), error_response(429), error_response(429))
    provider, sleeps = build(script)

    with pytest.raises(ProviderRateLimited) as info:
        provider.complete("hi")

    assert len(script.requests) == 3  # first try plus two retries
    assert len(sleeps) == 2
    assert "rate limit" in str(info.value).lower()
    assert KEY not in str(info.value)
    assert BODY_MARKER not in str(info.value)


def test_timeout_on_every_attempt_raises_provider_timeout() -> None:
    script = Script(*[httpx.ReadTimeout("slow") for _ in range(3)])
    provider, _ = build(script)

    with pytest.raises(ProviderTimeout):
        provider.complete("hi")

    assert len(script.requests) == 3


def test_backoff_doubles_between_retries() -> None:
    script = Script(error_response(500), error_response(500), error_response(500))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError):
        provider.complete("hi")

    assert len(sleeps) == 2
    assert sleeps[0] > 0
    assert sleeps[1] == pytest.approx(sleeps[0] * 2)


def test_jitter_is_added_to_the_backoff() -> None:
    script = Script(error_response(500), completion("ok"))
    sleeps: list[float] = []
    provider = GeminiProvider(
        SETTINGS,
        transport=httpx.MockTransport(script),
        sleep=sleeps.append,
        jitter=lambda: 0.2,
    )
    plain_script = Script(error_response(500), completion("ok"))
    plain, plain_sleeps = build(plain_script)

    provider.complete("hi")
    plain.complete("hi")

    assert sleeps[0] == pytest.approx(plain_sleeps[0] + 0.2)


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_other_client_errors_are_not_retried(status: int) -> None:
    script = Script(error_response(status), completion("never reached"))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError) as info:
        provider.complete("hi")

    assert len(script.requests) == 1
    assert sleeps == []
    assert KEY not in str(info.value)
    assert BODY_MARKER not in str(info.value)


# --- unreadable replies --------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, content=b"not json"),
        httpx.Response(200, json={}),
        httpx.Response(200, json={"choices": []}),
        httpx.Response(200, json={"choices": [{"message": {}}]}),
        completion(None),
        completion(123),
    ],
    ids=["not_json", "no_choices_key", "empty_choices", "no_content", "null", "number"],
)
def test_unreadable_response_is_an_error_and_not_retried(
    response: httpx.Response,
) -> None:
    script = Script(response, completion("never reached"))
    provider, _ = build(script)

    with pytest.raises(ProviderError):
        provider.complete("hi")

    assert len(script.requests) == 1


# --- logging -------------------------------------------------------------------


def test_call_is_logged_with_model_latency_and_tokens(
    caplog: pytest.LogCaptureFixture,
) -> None:
    usage = {"prompt_tokens": 11, "completion_tokens": 4, "total_tokens": 15}
    provider, _ = build(Script(completion("fine", usage)))

    with caplog.at_level(logging.INFO):
        provider.complete("a very private prompt")

    text = caplog.text
    assert "test-model" in text
    assert "latency_ms=" in text
    assert "prompt_tokens=11" in text
    assert "completion_tokens=4" in text
    assert "total_tokens=15" in text
    assert KEY not in text
    assert "a very private prompt" not in text


def test_logging_works_when_the_provider_reports_no_usage(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider, _ = build(Script(completion("fine")))

    with caplog.at_level(logging.INFO):
        provider.complete("hi")

    assert "test-model" in caplog.text
    assert "latency_ms=" in caplog.text


def test_failed_call_log_does_not_leak_key_or_output(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider, _ = build(Script(error_response(400)))

    with caplog.at_level(logging.INFO), pytest.raises(ProviderError):
        provider.complete("a very private prompt")

    assert "status=400" in caplog.text
    assert KEY not in caplog.text
    assert BODY_MARKER not in caplog.text
    assert "a very private prompt" not in caplog.text


# --- through the /chat endpoint ------------------------------------------------


ChatWith = Callable[[Script], tuple[TestClient, Script]]


@pytest.fixture
def chat_with(
    client_for: Callable[[LLMProvider], TestClient],
) -> ChatWith:
    def make(script: Script) -> tuple[TestClient, Script]:
        provider, _ = build(script)
        return client_for(provider), script

    return make


def test_endpoint_returns_llm_reply(chat_with: ChatWith) -> None:
    client, _ = chat_with(Script(completion("Real answer")))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json() == {"reply": "Real answer", "source": "llm"}


def test_endpoint_recovers_after_a_timeout(chat_with: ChatWith) -> None:
    client, script = chat_with(Script(httpx.ReadTimeout("slow"), completion("ok")))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json()["reply"] == "ok"
    assert len(script.requests) == 2


def test_endpoint_429_on_every_attempt_returns_clean_502(chat_with: ChatWith) -> None:
    client, script = chat_with(
        Script(error_response(429), error_response(429), error_response(429)),
    )

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert len(script.requests) == 3
    assert KEY not in response.text
    assert BODY_MARKER not in response.text


def test_endpoint_400_is_not_retried(chat_with: ChatWith) -> None:
    client, script = chat_with(Script(error_response(400)))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert len(script.requests) == 1
    assert BODY_MARKER not in response.text


def test_endpoint_timeouts_return_504(chat_with: ChatWith) -> None:
    client, _ = chat_with(Script(*[httpx.ReadTimeout("slow") for _ in range(3)]))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 504
    assert KEY not in response.text


@pytest.mark.parametrize(
    "text",
    ["", "   ", "x" * (MAX_REPLY_CHARS + 1)],
    ids=["empty", "blank", "oversized"],
)
def test_endpoint_rejects_empty_or_oversized_model_reply(
    chat_with: ChatWith,
    text: str,
) -> None:
    client, _ = chat_with(Script(completion(text)))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 502
    assert "xxxx" not in response.text
