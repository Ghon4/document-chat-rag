"""Answering a question from the stored documents, with citations.

The distance check comes first. When nothing stored is close enough, the fixed
refusal is returned and the language model is never called. Otherwise the model
gets the close chunks and an instruction to answer from them alone, and the
response lists those same chunks as its sources. A question that asks several
things is also searched once per part, so every part finds its own chunks.
"""

import logging
import re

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

# A question that asks two things ("how do I X, and how do I Y") has one
# embedding that sits between both topics, so the top chunks tend to cover only
# one of them and the model, seeing half the answer, refuses. Such a question is
# also searched once per part, and the closest chunks of each part are added.
# The distance limit above still decides what counts as close.
PART_K = 3  # chunks kept from each part's own search
MAX_PARTS = 3
# Both sides of a joint need this many words, so "before and after validators"
# or "path and query parameters" are not cut in two.
MIN_PART_WORDS = 6

# A joint that clearly separates two requests: a semicolon, ", and", or "and
# also" / "and then". A bare "and" is weaker ("before and after", "model and add").
_STRONG_JOINT = re.compile(r"\s*;\s+|,\s+and\s+(?:also\s+|then\s+)?|\s+and\s+(?:also|then)\s+", re.IGNORECASE)
_BARE_JOINT = re.compile(r"\s+and\s+", re.IGNORECASE)


def _long_enough(text: str) -> bool:
    return len(text.split()) >= MIN_PART_WORDS


def _cut(text: str, joint: re.Pattern[str]) -> list[str]:
    parts: list[str] = []
    start = 0
    for found in joint.finditer(text):
        if len(parts) == MAX_PARTS - 1:
            break
        if _long_enough(text[start : found.start()]) and _long_enough(text[found.end() :]):
            parts.append(text[start : found.start()])
            start = found.end()
    parts.append(text[start:])
    return parts


def split_question(question: str) -> list[str]:
    """The parts of a question that asks several things, or the question itself.

    The text is cut where two requests are joined, when both sides are long
    enough to be a question of their own, into at most MAX_PARTS parts. A
    semicolon, ", and" and "and also" are tried first; a bare "and" only when
    none of those splits the question. The question mark is dropped. A question
    without such a joint comes back as its only part.
    """
    text = " ".join(question.split()).rstrip("?").strip()
    parts = _cut(text, _STRONG_JOINT)
    if len(parts) == 1:
        parts = _cut(text, _BARE_JOINT)
    return parts


def _retrieve(question: str, user: str, k: int, retrieve: Retriever) -> list[Hit]:
    """The chunks for the whole question, plus the best chunks of each of its parts.

    A chunk found more than once is kept once, with its closest distance. The
    result is closest first, like a single search.
    """
    parts = split_question(question)
    hits = retrieve(question, user, k)
    if len(parts) < 2:
        return hits

    best: dict[tuple[str, int], Hit] = {}
    searches = [hits] + [retrieve(part, user, min(k, PART_K)) for part in parts]
    for found in searches:
        for hit in found:
            key = (hit.source, hit.chunk_index)
            if key not in best or hit.distance < best[key].distance:
                best[key] = hit
    logger.info("ask split into %d parts, %d chunks", len(parts), len(best))
    return sorted(best.values(), key=lambda hit: hit.distance)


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
    hits = _retrieve(question, user, k, retrieve)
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
