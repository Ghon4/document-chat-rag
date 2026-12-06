"""Streaming on the grounded path: POST /ask/stream.

The gate runs before anything is streamed, so a near miss is one refusal event
and no model call. A question that passes streams its answer and sends the
sources after the last word.
"""

import json
import time
from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider, FakeStreamProvider
from python_ai.ask import MAX_DISTANCE, REFUSAL, build_prompt
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import (
    MAX_REPLY_CHARS,
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.main import app, get_retriever
from python_ai.search import Hit

ClientFor = Callable[[LLMProvider], TestClient]

SECRET = "internal-detail-marker"

CLOSE = Hit("pytest-fixtures.md", 3, "A fixture is a function that provides test data.", 0.31)
NEXT = Hit("pytest-fixtures.md", 4, "Fixtures can be shared through conftest.py.", 0.42)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", 0.83)

QUESTION = "What is a fixture?"
ANSWER = "A fixture provides test data."


class FakeRetriever:
    """Stands in for the database search and records how it was called."""

    def __init__(self, hits: list[Hit] | Exception) -> None:
        self.hits = hits
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, question: str, user: str, k: int) -> list[Hit]:
        self.calls.append((question, user, k))
        if isinstance(self.hits, Exception):
            raise self.hits
        return self.hits


def ask_client(
    client_for: ClientFor,
    provider: LLMProvider,
    retriever: FakeRetriever,
) -> TestClient:
    client = client_for(provider)
    client.app.dependency_overrides[get_retriever] = lambda: retriever  # type: ignore[attr-defined]
    return client


def payload(**changes: Any) -> dict[str, Any]:
    return {"question": QUESTION, "user": "alice"} | changes


def parse_events(body: str) -> list[dict]:
    """Read the wire format: one data line per event, a blank line after each."""
    assert body.endswith("\n\n")
    events = []
    for block in body[: -len("\n\n")].split("\n\n"):
        assert block.startswith("data: ")
        assert "\n" not in block
        events.append(json.loads(block[len("data: "):]))
    return events


def post(client: TestClient, **changes: Any) -> list[dict]:
    response = client.post("/ask/stream", json=payload(**changes))
    assert response.status_code == 200
    return parse_events(response.text)


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


def text_of(events: list[dict]) -> str:
    return "".join(event["text"] for event in events if event["type"] == "delta")


# --- the refusal path never touches the model ----------------------------------


def test_a_near_miss_refuses_in_one_event_with_no_deltas(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever([FAR]))

    events = post(client)

    assert events == [{"type": "refusal", "answer": REFUSAL}]
    assert provider.messages == []


def test_the_refusal_does_not_wait_for_a_model(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever([FAR]))

    started = time.perf_counter()
    post(client)
    elapsed = time.perf_counter() - started

    assert elapsed < 1.0


def test_nothing_retrieved_also_refuses_in_one_event(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever([]))

    assert post(client) == [{"type": "refusal", "answer": REFUSAL}]
    assert provider.messages == []


def test_a_hit_exactly_at_the_threshold_is_answered(client_for: ClientFor) -> None:
    provider = FakeStreamProvider(ANSWER)
    client = ask_client(client_for, provider, FakeRetriever([Hit("a.md", 0, "text", MAX_DISTANCE)]))

    events = post(client)

    assert types(events) == ["delta", "sources", "done"]
    assert len(provider.messages) == 1


def test_a_chunk_over_the_threshold_is_not_sent_to_the_model(client_for: ClientFor) -> None:
    provider = FakeStreamProvider(ANSWER)
    client = ask_client(client_for, provider, FakeRetriever([CLOSE, FAR]))

    events = post(client)

    assert FAR.content not in provider.messages[0]
    assert [source["source"] for source in events[1]["sources"]] == ["pytest-fixtures.md"]


# --- the grounded path ---------------------------------------------------------


def test_deltas_stream_in_order_then_sources_then_exactly_one_done(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("A fixture ", "provides ", "test data.")
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    events = post(client)

    assert [event["text"] for event in events[:3]] == ["A fixture ", "provides ", "test data."]
    assert types(events) == ["delta", "delta", "delta", "sources", "done"]
    assert text_of(events) == ANSWER


def test_the_sources_land_after_the_last_word(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("A fixture ", "provides test data.")
    client = ask_client(client_for, provider, FakeRetriever([CLOSE, NEXT]))

    events = post(client)

    assert types(events)[-2:] == ["sources", "done"]
    assert types(events).index("sources") > max(i for i, kind in enumerate(types(events)) if kind == "delta")


def test_the_sources_are_the_close_chunks_with_their_distance_and_content(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider(ANSWER)
    client = ask_client(client_for, provider, FakeRetriever([CLOSE, NEXT]))

    events = post(client)

    assert events[-2] == {
        "type": "sources",
        "sources": [
            {
                "source": "pytest-fixtures.md",
                "chunk_index": 3,
                "distance": 0.31,
                "content": "A fixture is a function that provides test data.",
            },
            {
                "source": "pytest-fixtures.md",
                "chunk_index": 4,
                "distance": 0.42,
                "content": "Fixtures can be shared through conftest.py.",
            },
        ],
    }


def test_the_prompt_is_what_the_model_receives(client_for: ClientFor) -> None:
    provider = FakeStreamProvider(ANSWER)
    client = ask_client(client_for, provider, FakeRetriever([CLOSE, NEXT]))

    post(client)

    assert provider.messages == [build_prompt(QUESTION, [CLOSE, NEXT])]


def test_a_model_that_refuses_after_the_deltas_gets_a_refusal_event_not_sources(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("I do not have that ", "in the ingested documents.")
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    events = post(client)

    assert types(events) == ["delta", "delta", "refusal", "done"]
    assert events[-2] == {"type": "refusal", "answer": REFUSAL}
    assert "sources" not in types(events)


def test_the_stream_headers_stop_caching_and_buffering(client_for: ClientFor) -> None:
    provider = FakeStreamProvider(ANSWER)
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    response = client.post("/ask/stream", json=payload())

    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-accel-buffering"] == "no"


def test_text_with_newlines_and_unicode_stays_on_one_data_line(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("line one\n\nline two ", "héllo ✓")
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    events = post(client)

    assert events[0] == {"type": "delta", "text": "line one\n\nline two "}
    assert events[1] == {"type": "delta", "text": "héllo ✓"}


def test_empty_pieces_are_not_sent_as_deltas(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("a", "", "b")
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    assert types(post(client)) == ["delta", "delta", "sources", "done"]


# --- failures after the stream has started ------------------------------------


def test_provider_failure_mid_stream_gives_one_error_and_no_sources_or_done(
    client_for: ClientFor,
) -> None:
    provider = FakeStreamProvider("Hel", ProviderError("The model dropped the stream."))
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    events = post(client)

    assert events == [
        {"type": "delta", "text": "Hel"},
        {"type": "error", "message": "The model dropped the stream."},
    ]


def test_failure_before_the_first_delta_is_an_error_event_not_a_status(
    client_for: ClientFor,
) -> None:
    client = ask_client(client_for, FakeStreamProvider(ProviderTimeout("The model took too long.")), FakeRetriever([CLOSE]))

    events = post(client)

    assert events == [{"type": "error", "message": "The model took too long."}]


def test_unexpected_exception_becomes_a_generic_error_event(client_for: ClientFor) -> None:
    provider = FakeStreamProvider("Hel", RuntimeError(SECRET))
    client = ask_client(client_for, provider, FakeRetriever([CLOSE]))

    response = client.post("/ask/stream", json=payload())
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
def test_an_invalid_assembled_reply_is_an_error_event_with_no_sources(
    client_for: ClientFor,
    pieces: list[str],
) -> None:
    client = ask_client(client_for, FakeStreamProvider(*pieces), FakeRetriever([CLOSE]))

    events = post(client)

    assert types(events)[-1] == "error"
    assert "done" not in types(events)
    assert "sources" not in types(events)
    assert types(events).count("error") == 1
    assert "invalid" in events[-1]["message"].lower()


# --- before the stream starts --------------------------------------------------


def test_no_settings_returns_503_before_streaming() -> None:
    """Uses the real retriever and the real provider: no overrides and no settings."""
    client = TestClient(app)

    response = client.post("/ask/stream", json=payload())

    assert response.status_code == 503
    assert not response.headers["content-type"].startswith("text/event-stream")


def test_missing_key_with_chunks_returns_503_before_streaming() -> None:
    """The real provider, no LLM_API_KEY, and a retriever that does find chunks."""
    client = TestClient(app)
    app.dependency_overrides[get_retriever] = lambda: FakeRetriever([CLOSE])
    try:
        response = client.post("/ask/stream", json=payload())
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
    assert response.json() == {"detail": "The language model is not configured."}
    assert not response.headers["content-type"].startswith("text/event-stream")


def test_provider_not_configured_returns_503(client_for: ClientFor) -> None:
    client = ask_client(
        client_for,
        FakeStreamProvider(not_configured=True),
        FakeRetriever([CLOSE]),
    )

    response = client.post("/ask/stream", json=payload())

    assert response.status_code == 503
    assert not response.headers["content-type"].startswith("text/event-stream")


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (MissingDatabaseUrl("DATABASE_URL is not set. Add it to .env."), 503),
        (DatabaseUnavailable("Could not connect to the database."), 503),
        (ProviderError("The language model is rate limited right now. Try again soon."), 502),
        (ProviderTimeout("The language model took too long to answer."), 504),
    ],
)
def test_retrieval_failures_are_reported_and_nothing_is_streamed(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    provider = FakeStreamProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever(error))

    response = client.post("/ask/stream", json=payload())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)
    assert provider.messages == []


def test_a_database_error_does_not_leak_its_message(client_for: ClientFor) -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')
    client = ask_client(client_for, FakeStreamProvider("ok"), FakeRetriever(error))

    response = client.post("/ask/stream", json=payload())

    assert response.status_code == 503
    assert "db.example" not in response.text


# --- request validation and who is asking --------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"user": "alice"},
        {"question": QUESTION},
        {"question": "   ", "user": "alice"},
        {"question": QUESTION, "user": "  "},
        {"question": "x" * 2001, "user": "alice"},
        {"question": QUESTION, "user": "alice", "k": 0},
        {"question": QUESTION, "user": "alice", "k": 21},
        {"question": QUESTION, "user": "alice", "k": "many"},
    ],
    ids=[
        "no question",
        "no user",
        "blank question",
        "blank user",
        "question too long",
        "k is zero",
        "k too large",
        "k is text",
    ],
)
def test_a_bad_request_is_a_422_and_nothing_runs(
    client_for: ClientFor,
    body: dict[str, Any],
) -> None:
    provider = FakeStreamProvider("should never be used")
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, provider, retriever)

    response = client.post("/ask/stream", json=body)

    assert response.status_code == 422
    assert retriever.calls == []
    assert provider.messages == []


def test_retrieval_is_called_with_the_requesting_user_and_k(client_for: ClientFor) -> None:
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, FakeStreamProvider("ok"), retriever)

    post(client, user="alice", k=3)
    post(client, user="bob", question="Another one?")

    assert retriever.calls == [
        (QUESTION, "alice", 3),
        ("Another one?", "bob", 5),
    ]


# --- the one-piece endpoint is unchanged ---------------------------------------


def test_the_sync_endpoint_still_answers_in_one_piece(client_for: ClientFor) -> None:
    client = ask_client(client_for, FakeProvider(ANSWER), FakeRetriever([CLOSE]))

    response = client.post("/ask", json=payload())

    assert response.status_code == 200
    assert response.json() == {
        "answer": ANSWER,
        "sources": [
            {
                "source": "pytest-fixtures.md",
                "chunk_index": 3,
                "distance": 0.31,
                "content": "A fixture is a function that provides test data.",
            },
        ],
        "grounded": True,
    }


def test_a_rate_limited_model_is_a_429_and_nothing_is_streamed(client_for: ClientFor) -> None:
    message = "The language model is rate limited right now. Try again soon."
    provider = FakeStreamProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever(ProviderRateLimited(message)))

    response = client.post("/ask/stream", json=payload())

    assert response.status_code == 429
    assert response.json()["detail"] == message
    assert not response.headers["content-type"].startswith("text/event-stream")
    assert provider.messages == []
