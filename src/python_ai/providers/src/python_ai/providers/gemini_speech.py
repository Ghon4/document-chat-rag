"""Speech out from Gemini's own generateContent endpoint.

The chat and transcription calls go through the OpenAI-compatible path, which
has no speech output. This one talks to the native endpoint, so it keeps its
own small request and retry loop instead of borrowing the chat client's.

The models used here are on the free tier (Google's pricing page marks input
and output "Free of charge" for the Flash speech models), which is why the
voice layer costs nothing.
"""

import base64
import logging
import re
import time
from collections.abc import Callable
from urllib.parse import quote

import httpx

from python_ai.llm import (
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.settings import Settings
from python_ai.speech import SAMPLE_RATE, Speaker, pcm_to_wav

logger = logging.getLogger(__name__)

# One retry on a timeout or a 5xx: speech is not worth a long wait in front of
# someone who just pressed Speak.
ATTEMPTS = 2
RETRY_PAUSE_SECONDS = 0.5
# Speaking an answer takes longer than answering one, so the request gets at
# least this long even when the chat timeout is shorter.
MIN_TIMEOUT_SECONDS = 30.0

# "audio/L16;codec=pcm;rate=24000" is what the model reports for its samples.
_RATE = re.compile(r"rate=(\d+)")


class GeminiSpeaker(Speaker):
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._sleep = sleep

    def speak(self, text: str, voice: str | None = None) -> bytes:
        if not self._settings.api_key:
            raise ProviderNotConfigured("The speech model is not configured.")
        if not text.strip():
            raise ProviderError("There is nothing to read out.")

        started = time.monotonic()
        payload = self._payload(text, voice)
        url = (
            f"{self._settings.tts_base_url.rstrip('/')}"
            f"/models/{quote(self._settings.tts_model, safe='')}:generateContent"
        )
        headers = {
            "x-goog-api-key": self._settings.api_key,
            "Content-Type": "application/json",
        }
        timeout = max(self._settings.timeout_seconds, MIN_TIMEOUT_SECONDS)

        response: httpx.Response | None = None
        failure: Exception | None = None
        attempts = 0
        with httpx.Client(transport=self._transport) as client:
            while attempts < ATTEMPTS:
                attempts += 1
                try:
                    response = client.post(url, json=payload, headers=headers, timeout=timeout)
                except httpx.TimeoutException:
                    failure = ProviderTimeout("The speech model took too long to answer.")
                except httpx.NetworkError:
                    failure = ProviderError("The speech model could not be reached.")
                else:
                    if response.status_code < 400:
                        failure = None
                        break
                    # A 429 or a 4xx will not clear on a second try inside a
                    # request someone is waiting on.
                    if response.status_code == 429:
                        self._log("speak rate limited", started, attempts)
                        raise ProviderRateLimited(
                            "The speech model is rate limited right now. Try again soon."
                        )
                    if response.status_code < 500:
                        self._log("speak rejected", started, attempts)
                        raise ProviderError("The speech model rejected the request.")
                    failure = ProviderError("The speech model is temporarily unavailable.")
                if attempts < ATTEMPTS:
                    self._sleep(RETRY_PAUSE_SECONDS)

        if failure is not None or response is None:
            self._log("speak failed", started, attempts)
            raise failure if failure is not None else ProviderError(
                "The speech model is temporarily unavailable."
            )

        audio = self._read_audio(response)
        self._log("speak ok", started, attempts)
        return audio

    def _payload(self, text: str, voice: str | None) -> dict[str, object]:
        return {
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": (voice or self._settings.tts_voice).strip()
                            or self._settings.tts_voice,
                        }
                    }
                },
            },
        }

    def _read_audio(self, response: httpx.Response) -> bytes:
        try:
            body = response.json()
        except ValueError:
            raise ProviderError("The speech model returned an unreadable reply.") from None

        candidates = body.get("candidates") or []
        parts = ((candidates[0] or {}).get("content") or {}).get("parts") or []
        for part in parts:
            inline = (part or {}).get("inlineData") or (part or {}).get("inline_data")
            if not inline:
                continue
            data = inline.get("data")
            if not data:
                continue
            try:
                pcm = base64.b64decode(data, validate=True)
            except (ValueError, TypeError):
                raise ProviderError("The speech model returned unreadable audio.") from None
            mime = str(inline.get("mimeType") or inline.get("mime_type") or "")
            found = _RATE.search(mime)
            rate = int(found.group(1)) if found else SAMPLE_RATE
            return pcm_to_wav(pcm, rate)

        # A blocked prompt comes back as a promptFeedback and no candidates.
        raise ProviderError("The speech model did not return any audio.")

    def _log(self, event: str, started: float, attempts: int) -> None:
        logger.log(
            logging.INFO if event.endswith(" ok") else logging.WARNING,
            "%s model=%s latency_ms=%d attempts=%d",
            event,
            self._settings.tts_model,
            round((time.monotonic() - started) * 1000),
            attempts,
        )
