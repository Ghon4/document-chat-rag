"""Sentry tracing for the model calls and the agent's tool calls.

Tracing is off unless SENTRY_DSN is set: every helper here then does nothing and
the app behaves exactly as it did before. With a DSN, one model call becomes a
`gen_ai.chat` span carrying the prompt, the reply and the token counts, and one
tool call becomes a `gen_ai.execute_tool` span. Sentry's LangGraph integration
puts the graph and its nodes around them, so a run reads as one trace:
the graph, each turn's model call, each tool call, and the tokens they cost.

The attribute names are the ones Sentry's agent tracing expects, so the AI
dashboard can read the spans without any custom mapping.
"""

import json
import logging
import os
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any
from uuid import uuid4

import sentry_sdk

logger = logging.getLogger(__name__)

# How the run is labelled in Sentry, and which product answered the model call.
AGENT_NAME = "document-chat-rag agent"
PROVIDER_NAME = "google"

DEFAULT_TRACES_SAMPLE_RATE = 1.0
# How much of an unreadable reply is kept on the retry span.
MAX_RETRY_REPLY_CHARS = 2000
DEFAULT_ENVIRONMENT = "development"


def init_sentry(env: Mapping[str, str] | None = None) -> bool:
    """Start Sentry if SENTRY_DSN is set. Returns whether tracing is on."""
    env = os.environ if env is None else env
    dsn = (env.get("SENTRY_DSN") or "").strip()
    if not dsn:
        logger.info("sentry tracing off: SENTRY_DSN is not set")
        return False
    sentry_sdk.init(
        dsn=dsn,
        environment=(env.get("SENTRY_ENVIRONMENT") or "").strip() or DEFAULT_ENVIRONMENT,
        release=(env.get("SENTRY_RELEASE") or "").strip() or None,
        traces_sample_rate=sample_rate(env.get("SENTRY_TRACES_SAMPLE_RATE")),
        # Prompts and replies are what makes a trace useful here; everything
        # else that could identify a person stays off.
        data_collection={
            "user_info": False,
            "gen_ai": {"inputs": True, "outputs": True},
        },
    )
    logger.info("sentry tracing on")
    return True


def sample_rate(raw: str | None) -> float:
    """A traces sample rate from the environment, clamped to what Sentry accepts."""
    if raw is None or not raw.strip():
        return DEFAULT_TRACES_SAMPLE_RATE
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TRACES_SAMPLE_RATE
    return min(max(value, 0.0), 1.0)


def chat_attributes(model: str, prompt: str) -> dict[str, Any]:
    """What a model call's span says before the call is made."""
    return {
        "sentry.op": "gen_ai.chat",
        "gen_ai.operation.name": "chat",
        "gen_ai.provider.name": PROVIDER_NAME,
        "gen_ai.request.model": model,
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.input.messages": _messages([{"role": "user", "text": prompt}]),
    }


def reply_attributes(
    *,
    model: str,
    text: str,
    prompt_tokens: int | None,
    completion_tokens: int | None,
    total_tokens: int | None,
    finish_reason: str | None,
) -> dict[str, Any]:
    """What a model call's span says once the reply is in, including what it cost."""
    attributes: dict[str, Any] = {
        "gen_ai.response.model": model,
        "gen_ai.output.messages": _messages([{"role": "assistant", "text": text}]),
    }
    if finish_reason:
        attributes["gen_ai.response.finish_reasons"] = json.dumps([finish_reason])
    if prompt_tokens is not None:
        attributes["gen_ai.usage.input_tokens"] = prompt_tokens
    if completion_tokens is not None:
        attributes["gen_ai.usage.output_tokens"] = completion_tokens
    if total_tokens is not None:
        attributes["gen_ai.usage.total_tokens"] = total_tokens
    return attributes


def tool_attributes(name: str, description: str, args: Mapping[str, Any]) -> dict[str, Any]:
    """What a tool call's span says before the tool runs."""
    return {
        "sentry.op": "gen_ai.execute_tool",
        "gen_ai.operation.name": "execute_tool",
        "gen_ai.agent.name": AGENT_NAME,
        "gen_ai.tool.name": name,
        "gen_ai.tool.description": description,
        "gen_ai.tool.call.arguments": json.dumps(dict(args)),
    }


@contextmanager
def retry_span(reply: str, error: str) -> Iterator[Any]:
    """A span around the one retry after an unreadable reply.

    It is what makes the retry readable in the waterfall: the failed model call
    ends, this span opens carrying what the model sent and what was wrong with
    it, and the second model call runs inside it.
    """
    with sentry_sdk.start_span(
        name="parse error: reply was not a turn",
        attributes={
            "sentry.op": "gen_ai.retry",
            "gen_ai.operation.name": "retry",
            "gen_ai.agent.name": AGENT_NAME,
            "gen_ai.retry.reason": "unreadable_reply",
            "gen_ai.retry.error": error,
            "gen_ai.retry.reply": reply[:MAX_RETRY_REPLY_CHARS],
        },
    ) as span:
        yield span


@contextmanager
def chat_span(model: str, prompt: str) -> Iterator[Any]:
    """A `gen_ai.chat` span around one model call. A no-op span when tracing is off."""
    with sentry_sdk.start_span(name=f"chat {model}", attributes=chat_attributes(model, prompt)) as span:
        yield span


@contextmanager
def tool_span(name: str, description: str, args: Mapping[str, Any]) -> Iterator[Any]:
    """A `gen_ai.execute_tool` span around one tool call. A no-op span when tracing is off."""
    with sentry_sdk.start_span(name=f"execute_tool {name}", attributes=tool_attributes(name, description, args)) as span:
        yield span


def set_reply(span: Any, **fields: Any) -> None:
    """Put the reply and its token counts on a model call's span."""
    for name, value in reply_attributes(**fields).items():
        span.set_attribute(name, value)


def set_tool_result(span: Any, result: str) -> None:
    """Put what the tool returned on its span."""
    span.set_attribute("gen_ai.tool.call.result", json.dumps(result))


def record_failure(span: Any, exc: BaseException) -> None:
    """Mark a span as failed, with the exception's class as the error type."""
    span.status = "error"
    span.set_attribute("error.type", type(exc).__name__)
    span.set_attribute("sentry.status.message", str(exc))


def begin_agent_run(user: str) -> str:
    """Give one agent run its own conversation id, so its turns group together."""
    conversation_id = f"proposal-{uuid4().hex}"
    sentry_sdk.get_current_scope().set_conversation_id(conversation_id)
    if user:
        sentry_sdk.set_user({"id": user})
    return conversation_id


def end_agent_run() -> None:
    """Detach the conversation id from the scope once the run is over."""
    sentry_sdk.get_current_scope().remove_conversation_id()


def _messages(items: list[dict[str, str]]) -> str:
    """Messages in the shape Sentry's AI views read: role plus typed parts."""
    return json.dumps(
        [
            {"role": item["role"], "parts": [{"type": "text", "content": item["text"]}]}
            for item in items
        ]
    )
