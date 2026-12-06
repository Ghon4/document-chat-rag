import json
import logging
import time
from collections.abc import Callable, Iterator
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from python_ai.llm import (
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderTimeout,
)
from python_ai.providers import gemini
from python_ai.providers.gemini import GeminiProvider
from python_ai.settings import Settings

KEY = "test-secret-key"
BODY_MARKER = "raw-provider-output-marker"
PROMPT = "a very private prompt"

SETTINGS = Settings(
    api_key=KEY,
    base_url="https://llm.example/v1/",
    model="test-model",
    timeout_seconds=5.0,
)


def chunk(text: str | None = None, finish: str | None = None, **delta: object) -> dict:
    if text is not None:
        delta["content"] = text
    return {"choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}


def sse(*events: dict | str) -> bytes:
    """Encode events the way the provider sends them; a string is sent as-is."""
    parts = []
    for event in events:
        data = event if isinstance(event, str) else json.dumps(event)
        parts.append(f"data: {data}\n\n")
    return "".join(parts).encode()


class Chunks(httpx.SyncByteStream):
    """Sends the given byte chunks, then optionally fails like a dropped connection."""

    def __init__(
        self,
        *chunks: bytes,
        then: Exception | None = None,
        on_chunk: Callable[[int], None] | None = None,
    ) -> None:
        self.chunks = chunks
        self.then = then
        self.on_chunk = on_chunk

    def __iter__(self) -> Iterator[bytes]:
        for index, data in enumerate(self.chunks):
            if self.on_chunk is not None:
                self.on_chunk(index)
            yield data
        if self.then is not None:
            raise self.then


def stream_response(*events: dict | str) -> httpx.Response:
    return httpx.Response(
        200,
        content=sse(*events),
        headers={"Content-Type": "text/event-stream"},
    )


def ok(*texts: str) -> httpx.Response:
    """A complete streamed reply: one delta per text, a finish chunk and [DONE]."""
    return stream_response(*[chunk(text) for text in texts], chunk(finish="stop"), "[DONE]")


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


# --- request shape and parsing -------------------------------------------------


def test_stream_sends_the_expected_request() -> None:
    script = Script(ok("Hi"))
    provider, sleeps = build(script)

    assert list(provider.stream("Say hi")) == ["Hi"]

    assert sleeps == []
    assert len(script.requests) == 1
    request = script.requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://llm.example/v1/chat/completions"
    assert request.headers["Authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {
        "model": "test-model",
        "messages": [{"role": "user", "content": "Say hi"}],
        "stream": True,
        "temperature": 0.0,
    }


def test_deltas_are_yielded_in_order() -> None:
    provider, _ = build(Script(ok("Hel", "lo ", "wor", "ld")))

    assert list(provider.stream("hi")) == ["Hel", "lo ", "wor", "ld"]


def test_chunks_without_text_are_skipped() -> None:
    events = [
        chunk("", role="assistant"),
        chunk("A"),
        {"choices": [], "usage": {"total_tokens": 3}},
        {"choices": [{"index": 0, "delta": {}, "finish_reason": None}]},
        {"choices": [{"index": 0, "delta": {"content": None}}]},
        chunk("B"),
        chunk(finish="stop"),
        "[DONE]",
    ]
    provider, _ = build(Script(stream_response(*events)))

    assert list(provider.stream("hi")) == ["A", "B"]


def test_comments_and_blank_lines_between_events_are_ignored() -> None:
    body = b": keep-alive\n\n" + sse(chunk("A")) + b"\n\n" + sse(chunk("B"), "[DONE]")
    provider, _ = build(Script(httpx.Response(200, content=body)))

    assert list(provider.stream("hi")) == ["A", "B"]


def test_nothing_after_done_is_read() -> None:
    provider, _ = build(Script(stream_response(chunk("A"), "[DONE]", chunk("late"))))

    assert list(provider.stream("hi")) == ["A"]


def test_a_stream_that_ends_after_a_finish_reason_without_done_is_complete() -> None:
    provider, _ = build(Script(stream_response(chunk("A"), chunk(finish="stop"))))

    assert list(provider.stream("hi")) == ["A"]


def test_multibyte_character_split_across_network_chunks() -> None:
    body = sse(chunk("héllo ✓ 😀"), chunk(finish="stop"), "[DONE]")
    for cut in range(1, len(body)):
        script = Script(httpx.Response(200, stream=Chunks(body[:cut], body[cut:])))
        provider, _ = build(script)

        assert "".join(provider.stream("hi")) == "héllo ✓ 😀", f"cut at byte {cut}"


def test_missing_key_raises_when_stream_is_called_and_sends_nothing() -> None:
    script = Script()
    provider, _ = build(script, replace(SETTINGS, api_key=None))

    with pytest.raises(ProviderNotConfigured):
        provider.stream("hi")

    assert script.requests == []


# --- retries on the initial request ---------------------------------------------


def test_429_on_the_initial_request_is_retried_then_streams() -> None:
    script = Script(error_response(429, **{"Retry-After": "3"}), ok("Hel", "lo"))
    provider, sleeps = build(script)

    assert list(provider.stream("hi")) == ["Hel", "lo"]

    assert len(script.requests) == 2
    assert len(sleeps) == 1
    assert sleeps[0] >= 3


@pytest.mark.parametrize(
    "first",
    [
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("refused"),
        error_response(503),
        error_response(500),
    ],
    ids=["timeout", "connection_error", "503", "500"],
)
def test_other_initial_failures_are_retried_then_stream(
    first: httpx.Response | Exception,
) -> None:
    script = Script(first, ok("recovered"))
    provider, sleeps = build(script)

    assert list(provider.stream("hi")) == ["recovered"]

    assert len(script.requests) == 2
    assert len(sleeps) == 1


def test_429_on_every_attempt_fails_cleanly_when_iterated() -> None:
    script = Script(error_response(429), error_response(429), error_response(429))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError) as info:
        list(provider.stream("hi"))

    assert len(script.requests) == 3
    assert len(sleeps) == 2
    assert "rate limit" in str(info.value).lower()
    assert KEY not in str(info.value)
    assert BODY_MARKER not in str(info.value)


def test_timeout_on_every_attempt_raises_provider_timeout() -> None:
    provider, _ = build(Script(*[httpx.ReadTimeout("slow") for _ in range(3)]))

    with pytest.raises(ProviderTimeout):
        list(provider.stream("hi"))


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_other_client_errors_are_not_retried(status: int) -> None:
    script = Script(error_response(status), ok("never reached"))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError) as info:
        list(provider.stream("hi"))

    assert len(script.requests) == 1
    assert sleeps == []
    assert BODY_MARKER not in str(info.value)


def test_retry_after_longer_than_the_time_limit_gives_up_without_waiting() -> None:
    script = Script(error_response(429, **{"Retry-After": "3600"}), ok("late"))
    provider, sleeps = build(script)

    with pytest.raises(ProviderError):
        list(provider.stream("hi"))

    assert len(script.requests) == 1
    assert sleeps == []


# --- failures after the first delta are never retried ------------------------------


def test_connection_dropped_after_the_first_delta_is_not_retried() -> None:
    dropped = httpx.Response(
        200,
        stream=Chunks(sse(chunk("Hel")), then=httpx.ReadError("connection reset")),
    )
    script = Script(dropped, ok("never reached"))
    provider, sleeps = build(script)
    received: list[str] = []

    with pytest.raises(ProviderError) as info:
        for piece in provider.stream("hi"):
            received.append(piece)

    assert received == ["Hel"]
    assert len(script.requests) == 1
    assert sleeps == []
    assert "reset" not in str(info.value)


def test_timeout_after_the_first_delta_is_not_retried() -> None:
    slow = httpx.Response(
        200,
        stream=Chunks(sse(chunk("Hel")), then=httpx.ReadTimeout("slow")),
    )
    script = Script(slow, ok("never reached"))
    provider, sleeps = build(script)
    received: list[str] = []

    with pytest.raises(ProviderTimeout):
        for piece in provider.stream("hi"):
            received.append(piece)

    assert received == ["Hel"]
    assert len(script.requests) == 1
    assert sleeps == []


def test_a_stream_that_ends_without_done_or_finish_is_an_error() -> None:
    script = Script(stream_response(chunk("Hel")), ok("never reached"))
    provider, sleeps = build(script)
    received: list[str] = []

    with pytest.raises(ProviderError):
        for piece in provider.stream("hi"):
            received.append(piece)

    assert received == ["Hel"]
    assert len(script.requests) == 1
    assert sleeps == []


@pytest.mark.parametrize(
    "bad",
    ["not json", json.dumps({"choices": "nope"}), json.dumps([1, 2]), json.dumps({})],
    ids=["not_json", "bad_choices", "not_an_object", "no_choices_key"],
)
def test_an_unreadable_chunk_is_an_error_and_not_retried(bad: str) -> None:
    script = Script(stream_response(chunk("Hel"), bad, chunk("lo")), ok("never reached"))
    provider, sleeps = build(script)
    received: list[str] = []

    with pytest.raises(ProviderError) as info:
        for piece in provider.stream("hi"):
            received.append(piece)

    assert received == ["Hel"]
    assert len(script.requests) == 1
    assert sleeps == []
    assert "unreadable" in str(info.value).lower()
    assert bad not in str(info.value)


def test_total_time_limit_applies_while_reading_the_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = [1000.0]
    fake_time = SimpleNamespace(monotonic=lambda: now[0], sleep=time.sleep)
    monkeypatch.setattr(gemini, "time", fake_time)

    def jump_before_second_chunk(index: int) -> None:
        if index == 1:
            now[0] += 3600

    script = Script(
        httpx.Response(
            200,
            stream=Chunks(
                sse(chunk("A")),
                sse(chunk("B"), chunk(finish="stop"), "[DONE]"),
                on_chunk=jump_before_second_chunk,
            ),
        ),
    )
    provider, _ = build(script)
    received: list[str] = []

    with pytest.raises(ProviderTimeout):
        for piece in provider.stream("hi"):
            received.append(piece)

    assert received == ["A"]


# --- logging -------------------------------------------------------------------


def stream_records(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    return [record for record in caplog.records if "llm stream" in record.getMessage()]


def test_streamed_call_logs_one_line_with_model_latency_and_deltas(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider, _ = build(Script(ok("secret reply part one", " and two", " and three")))

    with caplog.at_level(logging.INFO):
        list(provider.stream(PROMPT))

    records = stream_records(caplog)
    assert len(records) == 1
    line = records[0].getMessage()
    assert "model=test-model" in line
    assert "latency_ms=" in line
    assert "deltas=3" in line
    assert KEY not in caplog.text
    assert PROMPT not in caplog.text
    assert "secret reply part" not in caplog.text


def test_failed_stream_logs_one_line_without_leaking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    dropped = httpx.Response(
        200,
        stream=Chunks(sse(chunk("secret reply part")), then=httpx.ReadError("reset")),
    )
    provider, _ = build(Script(dropped))

    with caplog.at_level(logging.INFO), pytest.raises(ProviderError):
        list(provider.stream(PROMPT))

    records = stream_records(caplog)
    assert len(records) == 1
    assert "deltas=1" in records[0].getMessage()
    assert KEY not in caplog.text
    assert PROMPT not in caplog.text
    assert "secret reply part" not in caplog.text


def test_failed_initial_request_logs_one_line(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider, _ = build(Script(error_response(400)))

    with caplog.at_level(logging.INFO), pytest.raises(ProviderError):
        list(provider.stream(PROMPT))

    records = stream_records(caplog)
    assert len(records) == 1
    assert "status=400" in records[0].getMessage()
    assert "deltas=0" in records[0].getMessage()
    assert BODY_MARKER not in caplog.text
    assert KEY not in caplog.text


def test_abandoned_stream_logs_one_line(caplog: pytest.LogCaptureFixture) -> None:
    provider, _ = build(Script(ok("A", "B", "C")))

    with caplog.at_level(logging.INFO):
        pieces = provider.stream("hi")
        assert next(pieces) == "A"
        pieces.close()

    assert len(stream_records(caplog)) == 1


# --- through the /chat/stream endpoint -----------------------------------------


ClientFor = Callable[[LLMProvider], TestClient]


def endpoint_events(client: TestClient) -> list[dict]:
    response = client.post("/chat/stream", json={"message": "hi"})
    assert response.status_code == 200
    assert KEY not in response.text
    assert BODY_MARKER not in response.text
    blocks = response.text.split("\n\n")
    assert blocks.pop() == ""
    return [json.loads(block.removeprefix("data: ")) for block in blocks]


def test_endpoint_retries_a_429_then_streams(client_for: ClientFor) -> None:
    script = Script(error_response(429), ok("Real ", "answer"))
    provider, sleeps = build(script)

    events = endpoint_events(client_for(provider))

    assert events == [
        {"type": "delta", "text": "Real "},
        {"type": "delta", "text": "answer"},
        {"type": "done", "source": "llm"},
    ]
    assert len(script.requests) == 2
    assert len(sleeps) == 1


def test_endpoint_does_not_retry_after_the_first_delta(client_for: ClientFor) -> None:
    dropped = httpx.Response(
        200,
        stream=Chunks(sse(chunk("Hel")), then=httpx.ReadError("reset")),
    )
    script = Script(dropped, ok("never reached"))
    provider, sleeps = build(script)

    events = endpoint_events(client_for(provider))

    assert [event["type"] for event in events] == ["delta", "error"]
    assert len(script.requests) == 1
    assert sleeps == []


def test_endpoint_reports_exhausted_retries_as_an_error_event(
    client_for: ClientFor,
) -> None:
    script = Script(error_response(429), error_response(429), error_response(429))
    provider, _ = build(script)

    events = endpoint_events(client_for(provider))

    assert [event["type"] for event in events] == ["error"]
    assert "rate limit" in events[0]["message"].lower()
    assert len(script.requests) == 3


def test_endpoint_turns_a_blank_streamed_reply_into_an_error(
    client_for: ClientFor,
) -> None:
    provider, _ = build(Script(ok("  ", "\n")))

    events = endpoint_events(client_for(provider))

    assert [event["type"] for event in events] == ["delta", "delta", "error"]
