"""Tests for POST /ask/voice and the checks on the clip that reaches it."""

import base64
import io
import wave
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider
from python_ai.ask import REFUSAL
from python_ai.llm import LLMProvider, ProviderError, ProviderRateLimited
from python_ai.main import get_retriever
from python_ai.search import Hit
from python_ai.voice import MAX_CLIP_SECONDS, ClipError, read_clip

ClientFor = Callable[[LLMProvider], TestClient]

CLOSE = Hit("pytest-fixtures.md", 3, "A fixture is a function that provides test data.", 0.31)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", 0.83)


def wav_base64(seconds: float, rate: int = 16000) -> str:
    """A silent mono WAV of the given length, as base64."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class VoiceProvider(FakeProvider):
    """A provider that also hears: it returns a fixed transcript."""

    def __init__(
        self,
        transcript: str = "What is a pytest fixture?",
        reply: str = "A fixture provides test data.",
        error: Exception | None = None,
        transcribe_error: Exception | None = None,
    ) -> None:
        super().__init__(reply=reply, error=error)
        self.transcript = transcript
        self.transcribe_error = transcribe_error
        self.clips: list[tuple[int, str]] = []

    def transcribe(self, clip: bytes, mime: str) -> str:
        self.clips.append((len(clip), mime))
        if self.transcribe_error is not None:
            raise self.transcribe_error
        return self.transcript


class FakeRetriever:
    """Stands in for the database search and records how it was called."""

    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, question: str, user: str, k: int) -> list[Hit]:
        self.calls.append((question, user, k))
        return self.hits


def voice_client(
    client_for: ClientFor,
    provider: LLMProvider,
    retriever: FakeRetriever,
) -> TestClient:
    client = client_for(provider)
    client.app.dependency_overrides[get_retriever] = lambda: retriever  # type: ignore[attr-defined]
    return client


def body(**changes: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "audio": wav_base64(1.0),
        "mime": "audio/wav",
        "user": "public",
        "k": 5,
    }
    payload.update(changes)
    return payload


# --- the clip ---------------------------------------------------------------


def test_a_one_second_wav_is_read() -> None:
    clip = read_clip(wav_base64(1.0))
    assert clip.mime == "audio/wav"
    assert clip.seconds == pytest.approx(1.0, abs=0.01)


def test_an_empty_clip_is_refused() -> None:
    with pytest.raises(ClipError, match="empty"):
        read_clip("")


def test_a_clip_that_is_not_base64_is_refused() -> None:
    with pytest.raises(ClipError, match="could not be read"):
        read_clip("not base64 at all")


def test_a_clip_that_is_not_a_wav_is_refused() -> None:
    with pytest.raises(ClipError, match="WAV"):
        read_clip(base64.b64encode(b"RIFF" + b"\x00" * 60).decode("ascii"))


def test_a_clip_too_short_to_hear_is_refused() -> None:
    with pytest.raises(ClipError, match="too short"):
        read_clip(wav_base64(0.05))


def test_a_clip_longer_than_the_limit_is_refused() -> None:
    with pytest.raises(ClipError, match="longer than"):
        read_clip(wav_base64(MAX_CLIP_SECONDS + 1))


def test_another_format_is_refused() -> None:
    with pytest.raises(ClipError, match="WAV"):
        read_clip(wav_base64(1.0), "audio/mpeg")


# --- the endpoint -----------------------------------------------------------


def test_the_transcript_is_answered_like_a_typed_question(client_for: ClientFor) -> None:
    provider = VoiceProvider()
    retriever = FakeRetriever([CLOSE])
    client = voice_client(client_for, provider, retriever)

    response = client.post("/ask/voice", json=body())

    assert response.status_code == 200
    payload = response.json()
    assert payload["transcript"] == "What is a pytest fixture?"
    assert payload["answer"] == "A fixture provides test data."
    assert payload["grounded"] is True
    assert [source["source"] for source in payload["sources"]] == ["pytest-fixtures.md"]
    assert retriever.calls == [("What is a pytest fixture?", "public", 5)]
    assert provider.clips and provider.clips[0][1] == "audio/wav"


def test_a_spoken_near_miss_refuses_without_asking_the_model(client_for: ClientFor) -> None:
    provider = VoiceProvider(transcript="How do I set up a Kubernetes ingress?")
    retriever = FakeRetriever([FAR])
    client = voice_client(client_for, provider, retriever)

    response = client.post("/ask/voice", json=body())

    assert response.status_code == 200
    payload = response.json()
    assert payload["grounded"] is False
    assert payload["answer"] == REFUSAL
    assert payload["sources"] == []
    assert provider.messages == []


def test_silence_refuses_without_asking_the_model(client_for: ClientFor) -> None:
    provider = VoiceProvider(transcript="silence")
    retriever = FakeRetriever([CLOSE])
    client = voice_client(client_for, provider, retriever)

    response = client.post("/ask/voice", json=body())

    assert response.status_code == 200
    payload = response.json()
    assert payload["transcript"] == ""
    assert payload["answer"] == REFUSAL
    assert provider.messages == []
    assert retriever.calls == []


def test_a_clip_that_cannot_be_read_answers_422(client_for: ClientFor) -> None:
    provider = VoiceProvider()
    client = voice_client(client_for, provider, FakeRetriever([CLOSE]))

    response = client.post("/ask/voice", json=body(audio=""))

    assert response.status_code == 422
    assert provider.clips == []


def test_a_rate_limited_model_answers_429(client_for: ClientFor) -> None:
    provider = VoiceProvider(transcribe_error=ProviderRateLimited("The language model is rate limited right now."))
    client = voice_client(client_for, provider, FakeRetriever([CLOSE]))

    response = client.post("/ask/voice", json=body())

    assert response.status_code == 429


def test_a_provider_without_hearing_answers_502(client_for: ClientFor) -> None:
    provider = FakeProvider()
    client = voice_client(client_for, provider, FakeRetriever([CLOSE]))

    response = client.post("/ask/voice", json=body())

    assert response.status_code == 502
