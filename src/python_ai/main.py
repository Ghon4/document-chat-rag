import json
import logging
from collections.abc import Iterator
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from python_ai.agent import StepLimitReached, run_agent
from python_ai.agent_graph import ClientFactory, ToolFailure, run_agent_graph, stdio_client_factory
from python_ai.ask import answer_question
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.documents import DocumentLister, list_from_database
from python_ai.llm import (
    LLMError,
    LLMProvider,
    ProviderNotConfigured,
    ProviderTimeout,
    validate_reply,
)
from python_ai.policy import PolicyViolation
from python_ai.providers.gemini import GeminiProvider
from python_ai.retrieval import Retriever, retrieve_from_database
from python_ai.schemas import (
    AskRequest,
    AskResponse,
    ChatRequest,
    ChatResponse,
    DocumentsQuery,
    DocumentsResponse,
    ProposalResponse,
    ProposeRequest,
)
from python_ai.settings import AgentEngine, load_settings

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


def get_retriever() -> Retriever:
    return retrieve_from_database


@app.post("/ask", response_model=AskResponse)
def ask(
    body: AskRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    retrieve: Annotated[Retriever, Depends(get_retriever)],
) -> AskResponse:
    try:
        return answer_question(body.question, body.user, body.k, retrieve=retrieve, provider=provider)
    except (MissingDatabaseUrl, DatabaseUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except psycopg.Error:
        # The driver's message can name the host, so it stays in the log only.
        logger.exception("ask failed while querying the document store")
        raise HTTPException(
            status_code=503,
            detail="The document store could not be queried.",
        ) from None
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ProviderTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


def get_github_repo() -> str | None:
    return load_settings().github_repo


def get_agent_engine() -> AgentEngine:
    return load_settings().agent_engine


def get_tool_connector() -> ClientFactory:
    return stdio_client_factory


@app.post("/agent/propose", response_model=ProposalResponse)
def agent_propose(
    body: ProposeRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    retrieve: Annotated[Retriever, Depends(get_retriever)],
    repo: Annotated[str | None, Depends(get_github_repo)],
    engine: Annotated[AgentEngine, Depends(get_agent_engine)],
    connect: Annotated[ClientFactory, Depends(get_tool_connector)],
) -> ProposalResponse:
    if repo is None:
        raise HTTPException(status_code=503, detail="GITHUB_REPO is not set. Add it to .env.")
    try:
        if engine == "loop":
            result = run_agent(body.goal, body.user, repo, retrieve=retrieve, provider=provider)
        else:
            result = run_agent_graph(body.goal, body.user, repo, provider=provider, connect=connect)
        return ProposalResponse(**result.proposal.model_dump(), trace=result.trace)
    except PolicyViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except (StepLimitReached, ToolFailure) as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    except (MissingDatabaseUrl, DatabaseUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except psycopg.Error:
        # The driver's message can name the host, so it stays in the log only.
        logger.exception("propose failed while querying the document store")
        raise HTTPException(
            status_code=503,
            detail="The document store could not be queried.",
        ) from None
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ProviderTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


def get_document_lister() -> DocumentLister:
    return list_from_database


@app.get("/documents", response_model=DocumentsResponse)
def documents(
    query: Annotated[DocumentsQuery, Query()],
    lister: Annotated[DocumentLister, Depends(get_document_lister)],
) -> DocumentsResponse:
    try:
        return DocumentsResponse(documents=lister(query.user))
    except (MissingDatabaseUrl, DatabaseUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except psycopg.Error:
        # The driver's message can name the host, so it stays in the log only.
        logger.exception("documents failed while querying the document store")
        raise HTTPException(
            status_code=503,
            detail="The document store could not be queried.",
        ) from None


def main() -> None:
    import uvicorn

    uvicorn.run("python_ai.main:app", host="0.0.0.0", port=8000, reload=True)
