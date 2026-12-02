import json
from dataclasses import replace

import httpx
import pytest

from python_ai.llm import ProviderError, ProviderNotConfigured, ProviderTimeout
from python_ai.providers.gemini import EMBED_BATCH_SIZE, GeminiProvider
from python_ai.settings import Settings

KEY = "test-secret-key"
BODY_MARKER = "raw-provider-output-marker"

SETTINGS = Settings(
    api_key=KEY,
    base_url="https://llm.example/v1/",
    model="chat-model",
    embedding_model="embedding-model",
    timeout_seconds=5.0,
)


def embeddings_response(vectors: list[list[float]], *, shuffle: bool = False) -> httpx.Response:
    data = [
        {"object": "embedding", "index": index, "embedding": vector}
        for index, vector in enumerate(vectors)
    ]
    if shuffle:
        data.reverse()
    return httpx.Response(200, json={"object": "list", "data": data})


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

    def inputs(self) -> list[list[str]]:
        return [json.loads(request.content)["input"] for request in self.requests]


class EchoLength:
    """Handler that answers every request with one vector per input text.

    The first number of each vector is the length of the text, so tests can tell
    which text each vector belongs to.
    """

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        texts = json.loads(request.content)["input"]
        return embeddings_response([[float(len(text)), 0.5] for text in texts])


def build(
    handler: object,
    settings: Settings = SETTINGS,
) -> tuple[GeminiProvider, list[float]]:
    sleeps: list[float] = []
    provider = GeminiProvider(
        settings,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        sleep=sleeps.append,
        jitter=lambda: 0.0,
    )
    return provider, sleeps


# --- request shape and success -------------------------------------------------


def test_embed_sends_the_expected_request_and_returns_the_vectors() -> None:
    script = Script(embeddings_response([[0.1, 0.2], [0.3, 0.4]]))
    provider, sleeps = build(script)

    assert provider.embed(["first", "second"]) == [[0.1, 0.2], [0.3, 0.4]]

    assert sleeps == []
    assert len(script.requests) == 1
    request = script.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://llm.example/v1/embeddings"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "embedding-model",
        "input": ["first", "second"],
    }


def test_vectors_are_returned_in_input_order_even_if_the_reply_is_shuffled() -> None:
    script = Script(embeddings_response([[1.0], [2.0], [3.0]], shuffle=True))
    provider, _ = build(script)

    assert provider.embed(["a", "b", "c"]) == [[1.0], [2.0], [3.0]]


def test_no_texts_means_no_request() -> None:
    script = Script()
    provider, _ = build(script)

    assert provider.embed([]) == []
    assert script.requests == []


def test_large_inputs_are_sent_in_batches_and_kept_in_order() -> None:
    handler = EchoLength()
    provider, _ = build(handler)
    texts = ["x" * (index + 1) for index in range(EMBED_BATCH_SIZE * 2 + 5)]

    vectors = provider.embed(texts)

    sizes = [len(json.loads(request.content)["input"]) for request in handler.requests]
    assert sizes == [EMBED_BATCH_SIZE, EMBED_BATCH_SIZE, 5]
    assert [vector[0] for vector in vectors] == [float(len(text)) for text in texts]


def test_batch_size_is_sensible() -> None:
    assert 1 < EMBED_BATCH_SIZE <= 100


# --- configuration -------------------------------------------------------------


def test_missing_key_is_reported_without_a_request() -> None:
    script = Script()
    provider, _ = build(script, replace(SETTINGS, api_key=None))

    with pytest.raises(ProviderNotConfigured):
        provider.embed(["hello"])

    assert script.requests == []


# --- retries -------------------------------------------------------------------


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_retryable_status_is_retried_and_then_succeeds(status: int) -> None:
    script = Script(error_response(status), embeddings_response([[1.0, 2.0]]))
    provider, sleeps = build(script)

    assert provider.embed(["hello"]) == [[1.0, 2.0]]

    assert len(script.requests) == 2
    assert sleeps == [0.5]


def test_retry_after_is_respected() -> None:
    script = Script(error_response(429, **{"Retry-After": "2"}), embeddings_response([[1.0]]))
    provider, sleeps = build(script)

    provider.embed(["hello"])

    assert sleeps == [2.0]


def test_a_failing_provider_is_tried_three_times_then_reported() -> None:
    script = Script(error_response(503), error_response(503), error_response(503))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError) as caught:
        provider.embed(["hello"])

    assert len(script.requests) == 3
    assert sleeps == [0.5, 1.0]
    assert BODY_MARKER not in str(caught.value)
    assert KEY not in str(caught.value)


def test_a_client_error_is_not_retried() -> None:
    script = Script(error_response(400))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError):
        provider.embed(["hello"])

    assert len(script.requests) == 1
    assert sleeps == []


def test_timeouts_are_retried_and_then_reported_as_a_timeout() -> None:
    script = Script(
        httpx.ReadTimeout("slow"),
        httpx.ReadTimeout("slow"),
        httpx.ReadTimeout("slow"),
    )
    provider, sleeps = build(script)

    with pytest.raises(ProviderTimeout):
        provider.embed(["hello"])

    assert len(script.requests) == 3
    assert len(sleeps) == 2


def test_a_dropped_connection_is_retried() -> None:
    script = Script(httpx.ConnectError("down"), embeddings_response([[1.0]]))
    provider, sleeps = build(script)

    assert provider.embed(["hello"]) == [[1.0]]
    assert len(sleeps) == 1


def test_each_batch_gets_its_own_retries() -> None:
    script = Script(
        embeddings_response([[1.0]] * EMBED_BATCH_SIZE),
        error_response(503),
        embeddings_response([[2.0]]),
    )
    provider, sleeps = build(script)

    vectors = provider.embed(["t"] * (EMBED_BATCH_SIZE + 1))

    assert vectors == [[1.0]] * EMBED_BATCH_SIZE + [[2.0]]
    assert len(script.requests) == 3
    assert len(sleeps) == 1


# --- unusable replies ----------------------------------------------------------


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="not json"),
        httpx.Response(200, json={"data": "nope"}),
        httpx.Response(200, json={"object": "list"}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": "abc"}]}),
        httpx.Response(200, json={"data": [{"index": 0, "embedding": []}]}),
    ],
    ids=["not-json", "data-not-a-list", "no-data", "vector-not-numbers", "empty-vector"],
)
def test_an_unreadable_reply_is_a_provider_error(response: httpx.Response) -> None:
    provider, _ = build(Script(response))

    with pytest.raises(ProviderError):
        provider.embed(["hello"])


def test_a_reply_with_the_wrong_number_of_vectors_is_rejected() -> None:
    provider, _ = build(Script(embeddings_response([[1.0], [2.0]])))

    with pytest.raises(ProviderError):
        provider.embed(["only one text"])


def test_vectors_of_different_lengths_are_rejected() -> None:
    provider, _ = build(Script(embeddings_response([[1.0, 2.0], [3.0]])))

    with pytest.raises(ProviderError):
        provider.embed(["a", "b"])


def test_vectors_of_different_lengths_across_batches_are_rejected() -> None:
    script = Script(
        embeddings_response([[1.0, 2.0]] * EMBED_BATCH_SIZE),
        embeddings_response([[3.0]]),
    )
    provider, _ = build(script)

    with pytest.raises(ProviderError):
        provider.embed(["t"] * (EMBED_BATCH_SIZE + 1))
