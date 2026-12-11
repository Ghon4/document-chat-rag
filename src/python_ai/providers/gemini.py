"""Chat provider for Gemini's OpenAI-compatible chat completions endpoint.

Every HTTP detail lives in this file. Pointing the app at another provider that
speaks the same protocol only needs different LLM_* settings; a provider with a
different protocol needs another class like this one.
"""

import base64
import json
import logging
import math
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from pydantic import BaseModel, Field, ValidationError

from python_ai import observability
from python_ai.llm import (
    LLMError,
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.settings import Settings

logger = logging.getLogger(__name__)

MAX_RETRIES = 2
BASE_DELAY_SECONDS = 0.5
MAX_JITTER_SECONDS = 0.25
# Texts per embeddings request. Small calls are friendlier to the free tier.
EMBED_BATCH_SIZE = 20
# Pause between embedding requests while ingesting.
EMBED_PAUSE_SECONDS = 1.0
# An embedding call that keeps getting 429 waits and retries for this long in total.
EMBED_PATIENCE_SECONDS = 600.0
RATE_LIMIT_BASE_DELAY_SECONDS = 2.0
RATE_LIMIT_MAX_DELAY_SECONDS = 60.0
# What the model is asked to do with the recording. It says the word silence
# when there is no speech, so an empty clip comes back as a refusal instead of
# an error.
TRANSCRIBE_INSTRUCTION = (
    "Write down exactly what is said in this recording, as one line of plain "
    "text, with no commentary and no quotation marks. If there is no speech, "
    "answer with the single word: silence"
)


class _Usage(BaseModel):
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class _Message(BaseModel):
    content: str


class _Choice(BaseModel):
    message: _Message
    finish_reason: str | None = None


class _Completion(BaseModel):
    choices: list[_Choice] = Field(min_length=1)
    usage: _Usage | None = None
    model: str | None = None


class _EmbeddingItem(BaseModel):
    index: int | None = None
    embedding: list[float] = Field(min_length=1)


class _Embeddings(BaseModel):
    data: list[_EmbeddingItem]


class _Delta(BaseModel):
    content: str | None = None


class _StreamChoice(BaseModel):
    delta: _Delta = _Delta()
    finish_reason: str | None = None


class _StreamChunk(BaseModel):
    choices: list[_StreamChoice]


@dataclass
class _Sent:
    """Result of the initial request: either a response or the failure to report."""

    attempts: int
    status: int | None
    response: httpx.Response | None = None
    failure: LLMError | None = None


def _random_jitter() -> float:
    return random.uniform(0, MAX_JITTER_SECONDS)


class _Pacer:
    """Waits before each request except the first."""

    def __init__(self, seconds: float, sleep: Callable[[float], None]) -> None:
        self._seconds = seconds
        self._sleep = sleep
        self._sent_one = False

    def before_request(self) -> None:
        if self._sent_one and self._seconds > 0:
            self._sleep(self._seconds)
        self._sent_one = True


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
        return ProviderRateLimited("The language model is rate limited right now. Try again soon.")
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
        self._require_key()
        payload = self._payload(message)
        # The span carries the prompt, the reply and what the call cost in
        # tokens, so one model call is readable in Sentry on its own.
        with observability.chat_span(self._settings.model, message) as span:
            return self._complete(payload, span)

    def _complete(self, payload: dict[str, object], span: object) -> str:
        started = time.monotonic()
        deadline = started + self._total_limit

        with httpx.Client(transport=self._transport) as client:
            sent = self._send_with_retries(
                client, "/chat/completions", payload, deadline, stream=False
            )

        if sent.response is None:
            self._log("llm call failed", started, sent.attempts, status=sent.status)
            assert sent.failure is not None
            observability.record_failure(span, sent.failure)
            raise sent.failure
        return self._read_reply(sent.response, started, sent.attempts, span=span)

    def transcribe(self, clip: bytes, mime: str) -> str:
        """Return what was said in the recording, as one line of plain text.

        Same key, same client, same retries as the chat calls: the audio travels
        as an input_audio part of one user message.
        """
        self._require_key()
        payload = self._audio_payload(clip, mime)

        started = time.monotonic()
        deadline = started + self._total_limit

        with httpx.Client(transport=self._transport) as client:
            sent = self._send_with_retries(
                client, "/chat/completions", payload, deadline, stream=False
            )

        if sent.response is None:
            self._log("transcribe failed", started, sent.attempts, status=sent.status)
            assert sent.failure is not None
            raise sent.failure
        return self._read_reply(sent.response, started, sent.attempts)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector per text, in the same order.

        Texts are sent in batches of EMBED_BATCH_SIZE, one request after the
        other with no pause. Each batch has its own retries; see _embed_batch.
        """
        return self._embed(texts, _Pacer(0.0, self._sleep))

    def paced_embedder(
        self,
        pause_seconds: float,
    ) -> Callable[[list[str]], list[list[float]]]:
        """Return an embed function that waits between requests.

        The wait is before every request except the first one the function ever
        sends, so it also spaces out separate calls, such as one per file.
        """
        pacer = _Pacer(pause_seconds, self._sleep)
        return lambda texts: self._embed(texts, pacer)

    def _embed(self, texts: list[str], pacer: _Pacer) -> list[list[float]]:
        self._require_key()
        vectors: list[list[float]] = []
        with httpx.Client(transport=self._transport) as client:
            for start in range(0, len(texts), EMBED_BATCH_SIZE):
                batch = texts[start:start + EMBED_BATCH_SIZE]
                pacer.before_request()
                vectors.extend(self._embed_batch(client, batch))

        if len({len(vector) for vector in vectors}) > 1:
            logger.warning(
                "embed unreadable model=%s reason=mixed_dimensions",
                self._settings.embedding_model,
            )
            raise ProviderError("The language model returned an unreadable reply.")
        return vectors

    def _embed_batch(self, client: httpx.Client, batch: list[str]) -> list[list[float]]:
        """Embed one batch. A 429 is waited out for up to EMBED_PATIENCE_SECONDS."""
        model = self._settings.embedding_model
        payload = {"model": model, "input": batch}
        started = time.monotonic()
        deadline = started + EMBED_PATIENCE_SECONDS

        sent = self._send_with_retries(
            client, "/embeddings", payload, deadline, stream=False, patient=True
        )
        if sent.response is None:
            self._log("embed failed", started, sent.attempts, model=model, status=sent.status)
            assert sent.failure is not None
            raise sent.failure

        try:
            items = _Embeddings.model_validate_json(sent.response.content).data
        except ValidationError:
            items = []
        if len(items) != len(batch):
            self._log("embed unreadable", started, sent.attempts, model=model, status=sent.status)
            raise ProviderError("The language model returned an unreadable reply.")

        # Each vector carries the index of its text; use it rather than the order.
        def position(i: int) -> int:
            index = items[i].index
            return i if index is None else index

        order = sorted(range(len(items)), key=position)
        self._log("embed ok", started, sent.attempts, model=model, texts=len(batch))
        return [items[i].embedding for i in order]

    def stream(self, message: str) -> Iterator[str]:
        # Checked here, not inside the generator, so a missing key is reported
        # before the caller starts a streaming response.
        self._require_key()
        return self._stream(self._payload(message) | {"stream": True})

    def _stream(self, payload: dict[str, object]) -> Iterator[str]:
        started = time.monotonic()
        deadline = started + self._total_limit
        deltas = 0

        with httpx.Client(transport=self._transport) as client:
            sent = self._send_with_retries(
                client, "/chat/completions", payload, deadline, stream=True
            )
            if sent.response is None:
                self._log(
                    "llm stream failed",
                    started,
                    sent.attempts,
                    status=sent.status,
                    deltas=0,
                )
                assert sent.failure is not None
                raise sent.failure

            response = sent.response
            try:
                for text in self._read_deltas(response, deadline):
                    deltas += 1
                    yield text
            except LLMError:
                self._log("llm stream failed", started, sent.attempts, deltas=deltas)
                raise
            except GeneratorExit:
                self._log("llm stream closed", started, sent.attempts, deltas=deltas)
                raise
            else:
                self._log("llm stream ok", started, sent.attempts, deltas=deltas)
            finally:
                response.close()

    def _require_key(self) -> None:
        if not self._settings.api_key:
            raise ProviderNotConfigured("The language model is not configured.")

    def _payload(self, message: str) -> dict[str, object]:
        # Pinned, so the same question gets the same answer. The grounded path
        # refuses in the reply itself when the excerpts do not cover the
        # question, and at the provider's default sampling that decision
        # flipped now and then on questions the documents do answer.
        return {
            "model": self._settings.model,
            "messages": [{"role": "user", "content": message}],
            "temperature": 0.0,
        }

    def _audio_payload(self, clip: bytes, mime: str) -> dict[str, object]:
        return {
            "model": self._settings.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": TRANSCRIBE_INSTRUCTION},
                        {
                            "type": "input_audio",
                            "input_audio": {
                                "data": base64.b64encode(clip).decode("ascii"),
                                "format": mime.rsplit("/", 1)[-1].lower() or "wav",
                            },
                        },
                    ],
                }
            ],
            "temperature": 0.0,
        }

    def _send_with_retries(
        self,
        client: httpx.Client,
        path: str,
        payload: dict[str, object],
        deadline: float,
        *,
        stream: bool,
        patient: bool = False,
    ) -> _Sent:
        """Send the request, retrying failures that are worth another try.

        Timeouts, network errors and 5xx get a couple of short retries. A 429 is
        retried the same way unless patient=True, which keeps waiting (honouring
        Retry-After) until the deadline. Other 4xx fail at once.

        With stream=True a successful response is returned with its body unread;
        the caller must close it.
        """
        settings = self._settings
        url = f"{settings.base_url.rstrip('/')}{path}"
        headers = {"Authorization": f"Bearer {settings.api_key}"}
        attempts = 0
        short_retries = 0
        limited = 0
        status: int | None = None

        while True:
            attempts += 1
            retry_after: float | None = None
            rate_limited = False
            timeout = min(settings.timeout_seconds, deadline - time.monotonic())
            try:
                request = client.build_request(
                    "POST",
                    url,
                    json=payload,
                    headers=headers,
                    timeout=timeout,
                )
                response = client.send(request, stream=stream)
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
                    return _Sent(attempts, status, response=response)
                failure = _error_for_status(status)
                retry_after = _retry_after_seconds(response)
                response.close()
                if status != 429 and status < 500:
                    break
                rate_limited = patient and status == 429

            if rate_limited:
                # Rate limits clear on their own, so wait for as long as it takes
                # (up to the deadline) instead of counting attempts.
                limited += 1
                backoff = min(
                    RATE_LIMIT_BASE_DELAY_SECONDS * 2 ** min(limited - 1, 10),
                    RATE_LIMIT_MAX_DELAY_SECONDS,
                )
            else:
                short_retries += 1
                if short_retries > MAX_RETRIES:
                    break
                backoff = BASE_DELAY_SECONDS * 2 ** (short_retries - 1)
            delay = backoff + self._jitter()
            if retry_after is not None:
                delay = max(delay, retry_after)
            if delay >= deadline - time.monotonic():
                break
            if rate_limited:
                logger.warning(
                    "llm rate limited path=%s waiting_seconds=%d attempts=%d",
                    path,
                    round(delay),
                    attempts,
                )
            self._sleep(delay)

        return _Sent(attempts, status, failure=failure)

    def _read_deltas(self, response: httpx.Response, deadline: float) -> Iterator[str]:
        """Yield the text of each delta in a streamed chat completion."""
        finished = False
        try:
            for line in response.iter_lines():
                if time.monotonic() > deadline:
                    raise ProviderTimeout("The language model took too long to answer.")
                if not line.startswith("data:"):
                    # Blank separators, comments and other SSE fields.
                    continue
                data = line[len("data:"):].strip()
                if data == "[DONE]":
                    finished = True
                    break
                try:
                    chunk = _StreamChunk.model_validate(json.loads(data))
                except (ValueError, ValidationError):
                    raise ProviderError(
                        "The language model returned an unreadable reply.",
                    ) from None
                for choice in chunk.choices:
                    if choice.finish_reason:
                        finished = True
                    if choice.delta.content:
                        yield choice.delta.content
        except httpx.TimeoutException:
            raise ProviderTimeout("The language model took too long to answer.") from None
        except httpx.HTTPError:
            raise ProviderError("The connection to the language model was lost.") from None

        if not finished:
            raise ProviderError("The language model stopped before finishing its reply.")

    def _read_reply(
        self,
        response: httpx.Response,
        started: float,
        attempts: int,
        *,
        span: object | None = None,
    ) -> str:
        try:
            completion = _Completion.model_validate_json(response.content)
        except ValidationError:
            self._log("llm call unreadable", started, attempts, status=response.status_code)
            failure = ProviderError("The language model returned an unreadable reply.")
            if span is not None:
                observability.record_failure(span, failure)
            raise failure from None

        usage = completion.usage or _Usage()
        self._log(
            "llm call ok",
            started,
            attempts,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
        )
        choice = completion.choices[0]
        if span is not None:
            observability.set_reply(
                span,
                model=completion.model or self._settings.model,
                text=choice.message.content,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
                finish_reason=choice.finish_reason,
            )
        return choice.message.content

    def _log(
        self,
        event: str,
        started: float,
        attempts: int,
        *,
        model: str | None = None,
        **fields: int | None,
    ) -> None:
        latency_ms = round((time.monotonic() - started) * 1000)
        extra = " ".join(f"{name}={value}" for name, value in fields.items())
        level = logging.INFO if event.endswith(" ok") else logging.WARNING
        logger.log(
            level,
            "%s model=%s latency_ms=%d attempts=%d %s",
            event,
            model or self._settings.model,
            latency_ms,
            attempts,
            extra,
        )
