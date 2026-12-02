"""Answering a question from the stored documents, with citations.

The distance check comes first. When nothing stored is close enough, the fixed
refusal is returned and the language model is never called. Otherwise the model
gets the close chunks and an instruction to answer from them alone, and the
response lists those same chunks as its sources.
"""

import logging

from python_ai.llm import LLMProvider, validate_reply
from python_ai.retrieval import Retriever
from python_ai.schemas import AskResponse, Citation
from python_ai.search import Hit

logger = logging.getLogger(__name__)

# Cosine distance: 0 is the same direction, larger is less related. A chunk
# further away than this is not used, and if no chunk is within it the question
# is refused. Real matches in the corpus sit around 0.3.
MAX_DISTANCE = 0.6

REFUSAL = "I do not have that in the ingested documents."


def refusal() -> AskResponse:
    return AskResponse(answer=REFUSAL, sources=[], grounded=False)


def build_prompt(question: str, hits: list[Hit]) -> str:
    """The one message sent to the model: the rules, the excerpts, then the question."""
    excerpts = "\n\n".join(
        f"[{number}] {hit.source}, chunk {hit.chunk_index}\n{hit.content}"
        for number, hit in enumerate(hits, start=1)
    )
    return (
        "Answer using only the excerpts below. Do not use outside knowledge. "
        "Write the answer in plain language.\n"
        f"If the excerpts do not contain the answer, reply with exactly this sentence "
        f"and nothing else: {REFUSAL}\n"
        "\n"
        f"Excerpts:\n\n{excerpts}\n"
        "\n"
        f"Question: {question}"
    )


def answer_question(
    question: str,
    user: str,
    k: int,
    *,
    retrieve: Retriever,
    provider: LLMProvider,
) -> AskResponse:
    """Retrieve the user's chunks, refuse if none are close, else answer from them."""
    hits = retrieve(question, user, k)
    close = [hit for hit in hits if hit.distance <= MAX_DISTANCE]
    if not close:
        best = min((hit.distance for hit in hits), default=None)
        logger.info("ask refused retrieved=%d best_distance=%s", len(hits), best)
        return refusal()

    answer = validate_reply(provider.complete(build_prompt(question, close)))
    if answer == REFUSAL:
        # The model looked at the excerpts and found nothing to answer with.
        logger.info("ask refused by the model chunks=%d", len(close))
        return refusal()

    best_distance = min(hit.distance for hit in close)
    logger.info("ask answered chunks=%d best_distance=%.4f", len(close), best_distance)
    return AskResponse(
        answer=answer,
        sources=[
            Citation(
                source=hit.source,
                chunk_index=hit.chunk_index,
                distance=hit.distance,
                content=hit.content,
            )
            for hit in close
        ],
        grounded=True,
    )
