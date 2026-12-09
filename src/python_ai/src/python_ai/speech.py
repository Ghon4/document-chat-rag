"""Turning an answer into audio the client can play.

The provider returns raw 16-bit samples; a browser needs a container around
them, so the bytes are wrapped in a WAV header here rather than in the
provider. Keeping the wrapper in one place means a second provider that speaks
a different sample rate only has to say what it produced.
"""

import io
import wave
from abc import ABC, abstractmethod

from python_ai.llm import ProviderError

# An answer is capped at 8000 characters by the reply validator; a spoken one
# is capped lower, because the free speech tier counts audio tokens and nobody
# listens to four minutes of it.
MAX_SPEAK_CHARS = 4000

# Gemini's speech models return 24 kHz, 16-bit, mono.
SAMPLE_RATE = 24000
SAMPLE_WIDTH = 2
CHANNELS = 1

# The default voice. Gemini's prebuilt voices are named; Kore is the plain one.
DEFAULT_VOICE = "Kore"
MAX_VOICE_CHARS = 40


def pcm_to_wav(
    pcm: bytes,
    rate: int = SAMPLE_RATE,
    *,
    width: int = SAMPLE_WIDTH,
    channels: int = CHANNELS,
) -> bytes:
    """Wrap raw little-endian samples in a WAV header."""
    if not pcm:
        raise ProviderError("The speech model returned no audio.")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        handle.writeframes(pcm)
    return buffer.getvalue()


def wav_seconds(audio: bytes) -> float:
    """How long the audio plays, read back from its own header."""
    with wave.open(io.BytesIO(audio), "rb") as handle:
        frames = handle.getnframes()
        rate = handle.getframerate()
    return frames / rate if rate else 0.0


class Speaker(ABC):
    """Anything that can turn text into a WAV."""

    @abstractmethod
    def speak(self, text: str, voice: str | None = None) -> bytes:
        """Return the spoken text as WAV bytes.

        Raises ProviderNotConfigured when there is no key, and the other
        ProviderError kinds when the call fails.
        """
