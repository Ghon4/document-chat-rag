import json
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from fakes import FakeStreamProvider
from python_ai.llm import (
    MAX_REPLY_CHARS,
    LLMProvider,
    ProviderError,
    ProviderTimeout,
)
from python_ai.main import app

ClientFor = Callable[[LLMProvider], TestClient]

SECRET = "internal-detail-marker"


def read_events(client: TestClient, url: str = "/chat/stream", message: str = "hi") -> list[dict]:
    """POST to the stream endpoint and check the wire format while parsing it."""
    response = client.post(url, json={"message": message})
    assert response.status_code == 200
    return parse_events(response.text)


def parse_events(body: str) -> list[dict]:
    assert body.endswith("\n\n")
    events = []
    for block in body[: -len("\n\n")].split("\n\n"):
        assert block.startswith("data: ")
        assert "\n" not in block
        events.append(json.loads(block[len("data: "):]))
    return events


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


# --- happy path ----------------------------------------------------------------


def test_deltas_stream_in_order_then_exactly_one_done(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("Par", "is is ", "the capital.")
    client = client_for(provider)

    events = read_events(client, message="  Capital of France? ")

    assert events == [
        {"type": "delta", "text": "Par"},
        {"type": "delta", "text": "is is "},
        {"type": "delta", "text": "the capital."},
        {"type": "done", "source": "llm"},
    ]
    assert provider.messages == ["Capital of France?"]


def test_wire_format_is_data_line_plus_blank_line(client_for: ClientFor) -> None:
    client = client_for(FakeStreamProvider("a", "b"))

    response = client.post("/chat/stream", json={"message": "hi"})

    assert response.headers["content-type"].startswith("text/event-stream")
    lines = response.text.split("\n")
    # "data: <json>", "", "data: <json>", "", "data: <json>", "" and the empty tail.
    assert len(lines) == 7
    assert lines[1] == lines[3] == lines[5] == lines[6] == ""
    for index in (0, 2, 4):
        assert lines[index].startswith("data: ")
        assert json.loads(lines[index][len("data: "):])["type"] in {"delta", "done"}


def test_text_with_newlines_and_unicode_stays_on_one_data_line(
    client_for: ClientFor,
) -> None:
    client = client_for(FakeStreamProvider("line one\n\nline two ", "héllo ✓"))

    events = read_events(client)

    assert events[0] == {"type": "delta", "text": "line one\n\nline two "}
    assert events[1] == {"type": "delta", "text": "héllo ✓"}
    assert types(events) == ["delta", "delta", "done"]


def test_empty_pieces_are_not_sent_as_deltas(client_for: ClientFor) -> None:
    client = client_for(FakeStreamProvider("a", "", "b"))

    events = read_events(client)

    assert types(events) == ["delta", "delta", "done"]


def test_reply_of_exactly_the_maximum_length_is_accepted(client_for: ClientFor) -> None:
    half = MAX_REPLY_CHARS // 2
    client = client_for(FakeStreamProvider("x" * half, "x" * half))

    assert types(read_events(client)) == ["delta", "delta", "done"]


# --- failures after the stream has started ------------------------------------


def test_provider_failure_mid_stream_gives_one_error_and_no_done(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("Hel", ProviderError("The model dropped the stream."))
    client = client_for(provider)

    events = read_events(client)

    assert events == [
        {"type": "delta", "text": "Hel"},
        {"type": "error", "message": "The model dropped the stream."},
    ]


def test_failure_before_the_first_delta_is_an_error_event_not_a_status(
    client_for: ClientFor,
) -> None:
    client = client_for(FakeStreamProvider(ProviderTimeout("The model took too long.")))

    events = read_events(client)

    assert events == [{"type": "error", "message": "The model took too long."}]


def test_unexpected_exception_becomes_a_generic_error_event(
    client_for: ClientFor,
) -> None:
    client = client_for(FakeStreamProvider("Hel", RuntimeError(SECRET)))

    response = client.post("/chat/stream", json={"message": "hi"})
    events = parse_events(response.text)

    assert types(events) == ["delta", "error"]
    assert SECRET not in response.text


@pytest.mark.parametrize(
    "pieces",
    [
        [],
        ["  ", "\n"],
        ["x" * MAX_REPLY_CHARS, "x"],
    ],
    ids=["no_pieces", "blank", "oversized"],
)
def test_invalid_assembled_reply_is_an_error_event(
    client_for: ClientFor,
    pieces: list[str],
) -> None:
    client = client_for(FakeStreamProvider(*pieces))

    events = read_events(client)

    assert types(events)[-1] == "error"
    assert "done" not in types(events)
    assert types(events).count("error") == 1
    assert "invalid" in events[-1]["message"].lower()


# --- before the stream starts --------------------------------------------------


def test_missing_key_returns_503_before_streaming() -> None:
    """Uses the real provider: no override and no LLM_API_KEY."""
    client = TestClient(app)

    response = client.post("/chat/stream", json={"message": "hi"})

    assert response.status_code == 503
    assert response.json() == {"detail": "The language model is not configured."}


def test_provider_not_configured_returns_503(client_for: ClientFor) -> None:
    client = client_for(FakeStreamProvider(not_configured=True))

    response = client.post("/chat/stream", json={"message": "hi"})

    assert response.status_code == 503
    assert not response.headers["content-type"].startswith("text/event-stream")


def test_fail_flag_returns_500_without_calling_the_provider(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("never sent")
    client = client_for(provider)

    response = client.post("/chat/stream?fail=true", json={"message": "boom"})

    assert response.status_code == 500
    assert response.json() == {"detail": "Simulated server failure"}
    assert provider.messages == []


def test_fail_flag_wins_over_missing_key() -> None:
    client = TestClient(app)

    response = client.post("/chat/stream?fail=true", json={"message": "boom"})

    assert response.status_code == 500


@pytest.mark.parametrize("message", ["", "   ", "x" * 5000])
def test_invalid_request_body_is_rejected_with_422(
    client_for: ClientFor,
    message: str,
) -> None:
    provider = FakeStreamProvider("never sent")
    client = client_for(provider)

    response = client.post("/chat/stream", json={"message": message})

    assert response.status_code == 422
    assert provider.messages == []


# --- the sync endpoint is untouched --------------------------------------------


def test_sync_chat_endpoint_still_returns_json(client_for: ClientFor) -> None:
    client = client_for(FakeStreamProvider("Hello ", "there"))

    response = client.post("/chat", json={"message": "hi"})

    assert response.status_code == 200
    assert response.json() == {"reply": "Hello there", "source": "llm"}
