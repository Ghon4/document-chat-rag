import logging
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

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


def main() -> None:
    import uvicorn

    uvicorn.run("python_ai.main:app", host="0.0.0.0", port=8000, reload=True)
