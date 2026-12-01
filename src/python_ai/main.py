import json
import logging
from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from python_ai.llm import (
    LLMError,
    LLMProvider,
    ProviderNotConfigured,
    ProviderTimeout,
    validate_reply,
)
from python_ai.providers.gemini import GeminiProvider
from python_ai.schemas import ChatRequest, ChatResponse
from python_ai.settings import load_settings

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="python-ai", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_provider() -> LLMProvider:
    return GeminiProvider(load_settings())


@app.post("/chat", response_model=ChatResponse)
def chat(
    body: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    fail: bool = Query(False, description="When true, simulate a server failure"),
) -> ChatResponse:
    if fail:
        raise HTTPException(status_code=500, detail="Simulated server failure")
    try:
        reply = validate_reply(provider.complete(body.message))
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ProviderTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return ChatResponse(reply=reply, source=provider.source)


def sse_event(payload: dict[str, str]) -> str:
    """One server-sent event: a single data line followed by a blank line."""
    return f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"


def stream_events(provider: LLMProvider, pieces: Iterator[str]) -> Iterator[str]:
    """Turn the provider's pieces into SSE events, ending in done or error."""
    parts: list[str] = []
    try:
        for piece in pieces:
            if not piece:
                continue
            parts.append(piece)
            yield sse_event({"type": "delta", "text": piece})
        validate_reply("".join(parts))
    except LLMError as exc:
        yield sse_event({"type": "error", "message": str(exc)})
    except Exception:
        logger.exception("unexpected failure while streaming a reply")
        message = "Something went wrong while streaming the reply."
        yield sse_event({"type": "error", "message": message})
    else:
        yield sse_event({"type": "done", "source": provider.source})
    finally:
        close = getattr(pieces, "close", None)
        if close is not None:
            close()


@app.post("/chat/stream")
def chat_stream(
    body: ChatRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    fail: bool = Query(False, description="When true, simulate a server failure"),
) -> StreamingResponse:
    if fail:
        raise HTTPException(status_code=500, detail="Simulated server failure")
    try:
        pieces = provider.stream(body.message)
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return StreamingResponse(
        stream_events(provider, pieces),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def main() -> None:
    import uvicorn

    uvicorn.run("python_ai.main:app", host="0.0.0.0", port=8000, reload=True)
