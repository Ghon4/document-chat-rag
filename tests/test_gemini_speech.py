"""Tests for the Gemini speech client: the request it sends and what it makes of
the answers that come back."""

import base64

import httpx
import pytest

from python_ai.llm import (
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.providers.gemini_speech import GeminiSpeaker
from python_ai.settings import load_settings
from python_ai.speech import wav_seconds

PCM = b"\x00\x00" * 24000  # one second at 24 kHz


def speaker(handler, **env) -> GeminiSpeaker:
    settings = load_settings({"LLM_API_KEY": "test-key", **env})
    return GeminiSpeaker(
        settings,
        transport=httpx.MockTransport(handler),  # type: ignore[arg-type]
        sleep=lambda _: None,
    )


def audio_body(data: bytes = PCM, mime: str = "audio/L16;codec=pcm;rate=24000") -> dict:
    return {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "inlineData": {
                                "mimeType": mime,
                                "data": base64.b64encode(data).decode("ascii"),
                            }
                        }
                    ]
                }
            }
        ]
    }


def test_asks_for_audio_and_returns_a_wav() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=audio_body())

    audio = speaker(handler).speak("A fixture is a function that provides test data.")

    assert audio[:4] == b"RIFF"
    assert wav_seconds(audio) == pytest.approx(1.0)
    request = seen[0]
    assert ":generateContent" in str(request.url)
    assert "gemini-2.5-flash-preview-tts" in str(request.url)
    assert request.headers["x-goog-api-key"] == "test-key"
    body = request.read().decode()
    assert '"responseModalities":["AUDIO"]' in body.replace(" ", "")
    assert '"voiceName":"Kore"' in body.replace(" ", "")


def test_sends_the_text_it_was_given() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=audio_body())

    speaker(handler).speak("Say this exact sentence.")

    assert "Say this exact sentence." in seen[0].read().decode()


def test_a_named_voice_is_used() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=audio_body())

    speaker(handler).speak("Hello.", "Puck")

    assert '"voiceName":"Puck"' in seen[0].read().decode().replace(" ", "")


def test_the_model_can_be_set_from_the_environment() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=audio_body())

    speaker(handler, TTS_MODEL="gemini-2.5-pro-preview-tts").speak("Hello.")

    assert "gemini-2.5-pro-preview-tts" in str(seen[0].url)


def test_keeps_the_sample_rate_the_model_reports() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=audio_body(b"\x00\x00" * 16000, "audio/L16;codec=pcm;rate=16000")
        )

    audio = speaker(handler).speak("Hello.")

    assert wav_seconds(audio) == pytest.approx(1.0)


def test_no_key_is_reported_before_any_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request should be sent without a key")

    settings = load_settings({})
    with pytest.raises(ProviderNotConfigured):
        GeminiSpeaker(settings, transport=httpx.MockTransport(handler)).speak("Hello.")


def test_rate_limiting_is_reported_and_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(429, json={"error": {"status": "RESOURCE_EXHAUSTED"}})

    with pytest.raises(ProviderRateLimited):
        speaker(handler).speak("Hello.")
    assert calls == 1


def test_a_server_error_is_tried_twice_then_reported() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={})

    with pytest.raises(ProviderError):
        speaker(handler).speak("Hello.")
    assert calls == 2


def test_a_rejected_request_is_not_retried() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={})

    with pytest.raises(ProviderError):
        speaker(handler).speak("Hello.")
    assert calls == 1


def test_a_timeout_is_tried_twice_then_reported() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderTimeout):
        speaker(handler).speak("Hello.")
    assert calls == 2


def test_a_reply_without_audio_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"candidates": [{"content": {"parts": []}}]})

    with pytest.raises(ProviderError):
        speaker(handler).speak("Hello.")


def test_unreadable_json_is_an_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json")

    with pytest.raises(ProviderError):
        speaker(handler).speak("Hello.")
