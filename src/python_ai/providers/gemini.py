"""Chat provider for Gemini's OpenAI-compatible chat completions endpoint.

Every HTTP detail lives in this file. Pointing the app at another provider that
speaks the same protocol only needs different LLM_* settings; a provider with a
different protocol needs another class like this one.
"""

import logging
import math
import random
import time
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from pydantic import BaseModel, Field, ValidationError

from python_ai.llm import (
    LLMError,
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderTimeout,
)
from python_ai.settings import Settings

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
BASE_DELAY_SECONDS = 0.5
MAX_JITTER_SECONDS = 0.25


class _Usage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class _Message(BaseModel):
    content: str


class _Choice(BaseModel):
    message: _Message


class _Completion(BaseModel):
    choices: list[_Choice] = Field(min_length=1)
    usage: _Usage | None = None


def _random_jitter() -> float:
    return random.uniform(0, MAX_JITTER_SECONDS)


def _retry_after_seconds(response: httpx.Response) -> float | None:
    """Read Retry-After, which is either a number of seconds or an HTTP date."""
    value = response.headers.get("Retry-After")
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - datetime.now(timezone.utc)).total_seconds()
    if not math.isfinite(seconds):
        return None
    return max(seconds, 0.0)


def _error_for_status(status: int) -> LLMError:
    if status == 429:
        return ProviderError("The language model is rate limited right now. Try again soon.")
    if status >= 500:
        return ProviderError("The language model is temporarily unavailable.")
    return ProviderError("The language model rejected the request.")


class GeminiProvider(LLMProvider):
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        jitter: Callable[[], float] = _random_jitter,
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._sleep = sleep
        self._jitter = jitter
        # Retries and waits together may not take longer than this.
        self._total_limit = settings.timeout_seconds * 2

    def complete(self, message: str) -> str:
        settings = self._settings
        if not settings.api_key:
            raise ProviderNotConfigured("The language model is not configured.")

        url = f"{settings.base_url.rstrip('/')}/chat/completions"
        headers = {"Authorization": f"Bearer {settings.api_key}"}
        payload = {
            "model": settings.model,
            "messages": [{"role": "user", "content": message}],
        }

        started = time.monotonic()
        deadline = started + self._total_limit
        attempts = 0
        status: int | None = None

        with httpx.Client(transport=self._transport) as client:
            while True:
                attempts += 1
                retry_after: float | None = None
                timeout = min(settings.timeout_seconds, deadline - time.monotonic())
                try:
                    response = client.post(
                        url,
                        json=payload,
                        headers=headers,
                        timeout=timeout,
                    )
                except httpx.TimeoutException:
                    failure: LLMError = ProviderTimeout(
                        "The language model took too long to answer.",
                    )
                except httpx.NetworkError:
                    failure = ProviderError("Could not reach the language model.")
                except httpx.HTTPError:
                    # Not worth retrying, for example a bad base URL.
                    failure = ProviderError("Could not reach the language model.")
                    break
                else:
                    status = response.status_code
                    if response.is_success:
                        return self._read_reply(response, started, attempts)
                    failure = _error_for_status(status)
                    if status != 429 and status < 500:
                        break
                    retry_after = _retry_after_seconds(response)

                if attempts > MAX_RETRIES:
                    break
                delay = BASE_DELAY_SECONDS * 2 ** (attempts - 1) + self._jitter()
                if retry_after is not None:
                    delay = max(delay, retry_after)
                if delay >= deadline - time.monotonic():
                    break
                self._sleep(delay)

        self._log("llm call failed", started, attempts, status=status)
        raise failure

    def _read_reply(
        self,
        response: httpx.Response,
        started: float,
        attempts: int,
    ) -> str:
        try:
            completion = _Completion.model_validate_json(response.content)
        except ValidationError:
            self._log("llm call unreadable", started, attempts, status=response.status_code)
            raise ProviderError("The language model returned an unreadable reply.") from None

        usage = completion.usage or _Usage()
        self._log(
            "llm call ok",
            started,
            attempts,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
        )
        return completion.choices[0].message.content

    def _log(self, event: str, started: float, attempts: int, **fields: int | None) -> None:
        latency_ms = round((time.monotonic() - started) * 1000)
        extra = " ".join(f"{name}={value}" for name, value in fields.items())
        level = logging.INFO if event == "llm call ok" else logging.WARNING
        logger.log(
            level,
            "%s model=%s latency_ms=%d attempts=%d %s",
            event,
            self._settings.model,
            latency_ms,
            attempts,
            extra,
        )
