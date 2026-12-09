"""Tests for the WAV wrapper the speech path returns."""

import io
import wave

import pytest

from python_ai.llm import ProviderError
from python_ai.speech import pcm_to_wav, wav_seconds


def test_wraps_samples_in_a_readable_header() -> None:
    audio = pcm_to_wav(b"\x00\x00" * 4800, 24000)

    assert audio[:4] == b"RIFF"
    assert audio[8:12] == b"WAVE"
    with wave.open(io.BytesIO(audio), "rb") as handle:
        assert handle.getnchannels() == 1
        assert handle.getsampwidth() == 2
        assert handle.getframerate() == 24000
        assert handle.getnframes() == 4800


def test_reports_the_length_it_was_given() -> None:
    audio = pcm_to_wav(b"\x00\x00" * 12000, 24000)

    assert wav_seconds(audio) == pytest.approx(0.5)


def test_keeps_the_rate_the_provider_used() -> None:
    audio = pcm_to_wav(b"\x00\x00" * 16000, 16000)

    assert wav_seconds(audio) == pytest.approx(1.0)


def test_empty_audio_is_an_error() -> None:
    with pytest.raises(ProviderError):
        pcm_to_wav(b"")
