"""Tests for POST /ask/speak: what it returns, and what it says when it cannot."""

import pytest
from fastapi.testclient import TestClient

from python_ai.llm import (
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.main import app, get_speaker
from python_ai.schemas import MAX_SPEAK_CHARS
from python_ai.speech import Speaker, pcm_to_wav, wav_seconds

ONE_SECOND = pcm_to_wav(b"\x00\x00" * 24000, 24000)


class FixedSpeaker(Speaker):
    def __init__(self, audio: bytes = ONE_SECOND) -> None:
        self.audio = audio
        self.calls: list[tuple[str, str | None]] = []

    def speak(self, text: str, voice: str | None = None) -> bytes:
        self.calls.append((text, voice))
        return self.audio


class FailingSpeaker(Speaker):
    def __init__(self, error: Exception) -> None:
        self.error = error

    def speak(self, text: str, voice: str | None = None) -> bytes:
        raise self.error


@pytest.fixture
def client_for_speaker():
    def build(speaker: Speaker) -> TestClient:
        app.dependency_overrides[get_speaker] = lambda: speaker
        return TestClient(app)

    yield build
    app.dependency_overrides.clear()


def test_returns_playable_audio(client_for_speaker) -> None:
    client = client_for_speaker(FixedSpeaker())

    response = client.post("/ask/speak", json={"text": "A fixture provides test data."})

    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["cache-control"] == "no-store"
    assert response.content[:4] == b"RIFF"
    assert wav_seconds(response.content) == pytest.approx(1.0)


def test_passes_the_text_and_the_voice_through(client_for_speaker) -> None:
    speaker = FixedSpeaker()
    client = client_for_speaker(speaker)

    client.post("/ask/speak", json={"text": "Read this.", "voice": "Puck"})

    assert speaker.calls == [("Read this.", "Puck")]


def test_blank_text_is_rejected(client_for_speaker) -> None:
    speaker = FixedSpeaker()
    client = client_for_speaker(speaker)

    response = client.post("/ask/speak", json={"text": "   "})

    assert response.status_code == 422
    assert speaker.calls == []


def test_text_over_the_limit_is_rejected(client_for_speaker) -> None:
    speaker = FixedSpeaker()
    client = client_for_speaker(speaker)

    response = client.post("/ask/speak", json={"text": "a" * (MAX_SPEAK_CHARS + 1)})

    assert response.status_code == 422
    assert speaker.calls == []


def test_no_key_answers_503(client_for_speaker) -> None:
    client = client_for_speaker(
        FailingSpeaker(ProviderNotConfigured("The speech model is not configured."))
    )

    response = client.post("/ask/speak", json={"text": "Hello."})

    assert response.status_code == 503


def test_rate_limiting_answers_429(client_for_speaker) -> None:
    client = client_for_speaker(
        FailingSpeaker(ProviderRateLimited("The speech model is rate limited right now."))
    )

    response = client.post("/ask/speak", json={"text": "Hello."})

    assert response.status_code == 429


def test_a_timeout_answers_504(client_for_speaker) -> None:
    client = client_for_speaker(
        FailingSpeaker(ProviderTimeout("The speech model took too long to answer."))
    )

    response = client.post("/ask/speak", json={"text": "Hello."})

    assert response.status_code == 504


def test_any_other_provider_failure_answers_502(client_for_speaker) -> None:
    client = client_for_speaker(FailingSpeaker(ProviderError("no audio")))

    response = client.post("/ask/speak", json={"text": "Hello."})

    assert response.status_code == 502


def test_the_endpoint_is_in_the_published_spec() -> None:
    with TestClient(app) as client:
        spec = client.get("/openapi.json").json()

    assert "/ask/speak" in spec["paths"]
    assert "audio/wav" in spec["paths"]["/ask/speak"]["post"]["responses"]["200"]["content"]
