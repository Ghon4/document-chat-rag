import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, Response, StreamingResponse

from python_ai.agent import StepLimitReached, run_agent
from python_ai.agent_graph import (
    ClientFactory,
    ToolFailure,
    run_agent_graph,
    stdio_client_factory,
)
from python_ai.approval import (
    ExecutionFailed,
    ProposalConflict,
    execute_proposal,
    record_proposal,
    record_refusal,
    reject_proposal,
)
from python_ai.ask import (
    REFUSAL,
    answer_question,
    build_prompt,
    citations,
    prepare_question,
)
from python_ai.audit import AuditLog, PgAuditLog
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl, load_db_settings
from python_ai.db import connect as connect_database
from python_ai.documents import DocumentLister, list_from_database
from python_ai.github_client import GitHubIssueClient, IssueCreator
from python_ai.observability import init_sentry
from python_ai.llm import (
    LLMError,
    LLMProvider,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
    validate_reply,
)
from python_ai.policy import PolicyViolation
from python_ai.proposals import (
    PgProposalStore,
    ProposalNotFound,
    ProposalStore,
    StoredProposal,
)
from python_ai.providers.gemini import GeminiProvider
from python_ai.providers.gemini_speech import GeminiSpeaker
from python_ai.retrieval import Retriever, retrieve_from_database
from python_ai.schemas import (
    AskRequest,
    AskResponse,
    AskVoiceRequest,
    AskVoiceResponse,
    ChatRequest,
    ChatResponse,
    DecisionRequest,
    DocumentsQuery,
    DocumentsResponse,
    ProposalResponse,
    ProposalsQuery,
    ProposalsResponse,
    ProposalView,
    ProposeRequest,
    SpeakRequest,
)
from python_ai.search import Hit
from python_ai.settings import AgentEngine, load_settings
from python_ai.speech import Speaker
from python_ai.voice import ClipError, read_clip

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Started before the app so the FastAPI integration is in place for the
# first request. Without SENTRY_DSN this is a no-op.
init_sentry()

app = FastAPI(title="python-ai", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/", include_in_schema=False)
def root() -> RedirectResponse:
    return RedirectResponse(url="/docs")


def get_provider() -> LLMProvider:
    return GeminiProvider(load_settings())


def get_speaker() -> Speaker:
    return GeminiSpeaker(load_settings())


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


def sse_event(payload: dict[str, object]) -> str:
    """One server-sent event: a single data line followed by a blank line."""
    return f"data: {json.dumps(payload, separators=(',', ':'))}\n\n"


# A streamed response is never cached and never buffered by a proxy in front of it.
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


def stream_reply(
    provider: LLMProvider,
    pieces: Iterator[str],
    tail: Callable[[str], Iterator[str]] | None = None,
) -> Iterator[str]:
    """Send the provider's pieces as delta events, then the tail, then done.

    The whole reply is validated before the tail runs, so a reply that comes out
    blank or too long is one error event and no done. A failure part-way is
    final: the reply is never restarted.
    """
    parts: list[str] = []
    try:
        for piece in pieces:
            if not piece:
                continue
            parts.append(piece)
            yield sse_event({"type": "delta", "text": piece})
        answer = validate_reply("".join(parts))
    except LLMError as exc:
        yield sse_event({"type": "error", "message": str(exc)})
    except Exception:
        logger.exception("unexpected failure while streaming a reply")
        message = "Something went wrong while streaming the reply."
        yield sse_event({"type": "error", "message": message})
    else:
        if tail is not None:
            yield from tail(answer)
        yield sse_event({"type": "done", "source": provider.source})
    finally:
        close = getattr(pieces, "close", None)
        if close is not None:
            close()


def stream_events(provider: LLMProvider, pieces: Iterator[str]) -> Iterator[str]:
    """Turn the provider's pieces into SSE events, ending in done or error."""
    yield from stream_reply(provider, pieces)


def grounded_tail(answer: str, hits: list[Hit]) -> Iterator[str]:
    """What follows the last word of a grounded answer: its sources, or a refusal.

    The sources go out only once the answer is complete, so the app can show the
    text arriving and attach the citations afterwards. A reply that turns out to
    be the refusal sentence gets a refusal event instead, because there is
    nothing to cite.
    """
    if answer == REFUSAL:
        logger.info("ask refused by the model chunks=%d", len(hits))
        yield sse_event({"type": "refusal", "answer": REFUSAL})
        return

    best_distance = min(hit.distance for hit in hits)
    logger.info("ask answered chunks=%d best_distance=%.4f", len(hits), best_distance)
    yield sse_event(
        {"type": "sources", "sources": [citation.model_dump() for citation in citations(hits)]}
    )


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
        headers=SSE_HEADERS,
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
    except ProviderRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None


@app.post("/ask/voice", response_model=AskVoiceResponse)
def ask_voice(
    body: AskVoiceRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    retrieve: Annotated[Retriever, Depends(get_retriever)],
) -> AskVoiceResponse:
    """Answer a spoken question: check the clip, transcribe it, then answer it.

    The transcript goes through the same search, the same 0.6 gate and the same
    prompt as a typed question, so a spoken near-miss refuses exactly like a
    typed one. A clip with nothing in it refuses before any model call.
    """
    try:
        clip = read_clip(body.audio, body.mime)
    except ClipError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None

    try:
        transcript = provider.transcribe(clip.audio, clip.mime).strip()
        if not transcript or transcript.rstrip(".").lower() == "silence":
            logger.info("voice refused: nothing was said")
            return AskVoiceResponse(transcript="", answer=REFUSAL, sources=[], grounded=False)
        answer = answer_question(
            transcript, body.user, body.k, retrieve=retrieve, provider=provider
        )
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
    except ProviderRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    return AskVoiceResponse(
        transcript=transcript,
        answer=answer.answer,
        sources=answer.sources,
        grounded=answer.grounded,
    )


@app.post(
    "/ask/speak",
    responses={200: {"content": {"audio/wav": {}}, "description": "The text read out, as WAV audio"}},
)
def ask_speak(
    body: SpeakRequest,
    speaker: Annotated[Speaker, Depends(get_speaker)],
) -> Response:
    """Read an answer out loud with the speech model.

    The client plays these bytes. When this endpoint fails for any reason the
    client falls back to the device's own voice, so a refusal here is quiet
    rather than a dead button.
    """
    try:
        audio = speaker.speak(body.text, body.voice)
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ProviderTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from None
    except ProviderRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/ask/stream")
def ask_stream(
    body: AskRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    retrieve: Annotated[Retriever, Depends(get_retriever)],
) -> StreamingResponse:
    """The same answer as /ask, streamed, with its sources after the last word.

    The search and the distance check run before anything is streamed, so a
    question the documents do not cover is one refusal event and no model call.
    Otherwise the answer arrives as delta events, then one sources event, then
    done. A failure part-way is one error event and no done.
    """
    try:
        close = prepare_question(body.question, body.user, body.k, retrieve=retrieve)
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
        # Retrieval embeds the question, so the model can fail before the gate does.
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except ProviderTimeout as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from None
    except ProviderRateLimited as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    if not close:
        # The refusal never streams: one event, no deltas, no model call.
        return StreamingResponse(
            iter([sse_event({"type": "refusal", "answer": REFUSAL})]),
            media_type="text/event-stream",
            headers=SSE_HEADERS,
        )

    try:
        pieces = provider.stream(build_prompt(body.question, close))
    except ProviderNotConfigured as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    return StreamingResponse(
        stream_reply(provider, pieces, tail=lambda answer: grounded_tail(answer, close)),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
    )


def get_github_repo() -> str | None:
    return load_settings().github_repo


def get_agent_engine() -> AgentEngine:
    return load_settings().agent_engine


def get_tool_connector() -> ClientFactory:
    return stdio_client_factory


def get_connection() -> Iterator[psycopg.Connection]:
    """One database connection for the request, closed when it ends.

    The proposal store and the audit log share it, so a request opens one.
    """
    try:
        conn = connect_database(load_db_settings())
    except (MissingDatabaseUrl, DatabaseUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    try:
        yield conn
    finally:
        conn.close()


def get_proposal_store(conn: Annotated[psycopg.Connection, Depends(get_connection)]) -> ProposalStore:
    return PgProposalStore(conn)


def get_audit_log(conn: Annotated[psycopg.Connection, Depends(get_connection)]) -> AuditLog:
    return PgAuditLog(conn)


def get_issue_creator() -> IssueCreator:
    """The GitHub client, built from GITHUB_REPO and GITHUB_TOKEN. 503 if either is missing."""
    settings = load_settings()
    if settings.github_repo is None:
        raise HTTPException(status_code=503, detail="GITHUB_REPO is not set. Add it to .env.")
    if settings.github_token is None:
        raise HTTPException(status_code=503, detail="GITHUB_TOKEN is not set. Add it to .env.")
    return GitHubIssueClient(settings.github_repo, settings.github_token)


@contextmanager
def store_errors(action: str) -> Iterator[None]:
    """Report a database failure as a 503 that does not repeat the driver's message."""
    try:
        yield
    except psycopg.Error:
        # The driver's message can name the host, so it stays in the log only.
        logger.exception("%s failed while using the proposal store", action)
        raise HTTPException(status_code=503, detail="The proposal store could not be used.") from None


def proposal_view(record: StoredProposal) -> ProposalView:
    result = record.result
    return ProposalView(
        **record.proposal.model_dump(),
        id=record.id,
        status=record.status,
        issue_url=result.issue_url if result else None,
        issue_number=result.issue_number if result else None,
        error=record.error,
    )


@app.post("/agent/propose", response_model=ProposalResponse)
def agent_propose(
    body: ProposeRequest,
    provider: Annotated[LLMProvider, Depends(get_provider)],
    retrieve: Annotated[Retriever, Depends(get_retriever)],
    repo: Annotated[str | None, Depends(get_github_repo)],
    engine: Annotated[AgentEngine, Depends(get_agent_engine)],
    connect: Annotated[ClientFactory, Depends(get_tool_connector)],
    store: Annotated[ProposalStore, Depends(get_proposal_store)],
    audit: Annotated[AuditLog, Depends(get_audit_log)],
) -> ProposalResponse:
    if repo is None:
        raise HTTPException(status_code=503, detail="GITHUB_REPO is not set. Add it to .env.")
    try:
        if engine == "loop":
            result = run_agent(body.goal, body.user, repo, retrieve=retrieve, provider=provider)
        else:
            result = run_agent_graph(body.goal, body.user, repo, provider=provider, connect=connect)
    except PolicyViolation as exc:
        with store_errors("propose"):
            record_refusal(body.user, str(exc), audit=audit)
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
    with store_errors("propose"):
        record = record_proposal(body.user, result.proposal, store=store, audit=audit)
    return ProposalResponse(
        **result.proposal.model_dump(), id=record.id, status=record.status, trace=result.trace
    )


@app.get("/agent/proposals", response_model=ProposalsResponse)
def agent_proposals(
    query: Annotated[ProposalsQuery, Query()],
    store: Annotated[ProposalStore, Depends(get_proposal_store)],
) -> ProposalsResponse:
    """The user's own proposals, newest first."""
    with store_errors("list proposals"):
        records = store.list_for(query.user)
    return ProposalsResponse(proposals=[proposal_view(record) for record in reversed(records)])


@app.post("/agent/execute", response_model=ProposalView)
def agent_execute(
    body: DecisionRequest,
    store: Annotated[ProposalStore, Depends(get_proposal_store)],
    audit: Annotated[AuditLog, Depends(get_audit_log)],
    github: Annotated[IssueCreator, Depends(get_issue_creator)],
    repo: Annotated[str | None, Depends(get_github_repo)],
) -> ProposalView:
    """Approve a proposal. This is the only way an issue is ever created.

    It sends one request to GitHub, once per proposal. Approving the same id
    again returns the stored result.
    """
    if repo is None:
        raise HTTPException(status_code=503, detail="GITHUB_REPO is not set. Add it to .env.")
    try:
        with store_errors("execute"):
            record = execute_proposal(
                body.user, body.proposal_id, repo=repo, store=store, audit=audit, github=github
            )
    except ProposalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except PolicyViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from None
    except ProposalConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    except ExecutionFailed as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return proposal_view(record)


@app.post("/agent/reject", response_model=ProposalView)
def agent_reject(
    body: DecisionRequest,
    store: Annotated[ProposalStore, Depends(get_proposal_store)],
    audit: Annotated[AuditLog, Depends(get_audit_log)],
) -> ProposalView:
    """Reject a pending proposal. Nothing is sent to GitHub."""
    try:
        with store_errors("reject"):
            record = reject_proposal(body.user, body.proposal_id, store=store, audit=audit)
    except ProposalNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None
    except ProposalConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from None
    return proposal_view(record)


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
