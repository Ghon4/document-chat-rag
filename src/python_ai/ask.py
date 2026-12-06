"""Answering a question from the stored documents, with citations.

The distance check comes first. When nothing stored is close enough, the fixed
refusal is returned and the language model is never called. Otherwise the model
gets the close chunks and an instruction to answer from them alone, and the
response lists those same chunks as its sources. A question that asks several
things is also searched once per part, so every part finds its own chunks.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass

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


@dataclass(frozen=True)
class Search:
    """One search that was run: what it was called, the text searched, what it found."""

    label: str  # "whole question", "part 1", "part 2", ...
    text: str
    hits: list[Hit]


@dataclass(frozen=True)
class Retrieval:
    """Everything retrieval did for one question, so a run can show where each chunk came from."""

    parts: list[str]  # what split_question returned; one item when the question was not split
    searches: list[Search]
    hits: list[Hit]  # the searches merged, closest first


OnRetrieval = Callable[[Retrieval], None]


def retrieve_chunks(question: str, user: str, k: int, retrieve: Retriever) -> Retrieval:
    """The chunks for the whole question, plus the best chunks of each of its parts.

    A chunk found more than once is kept once, with its closest distance. The
    merged chunks are closest first, like a single search.
    """
    parts = split_question(question)
    whole = Search("whole question", question, retrieve(question, user, k))
    if len(parts) < 2:
        return Retrieval(parts, [whole], whole.hits)

    searches = [whole] + [
        Search(f"part {number}", part, retrieve(part, user, min(k, PART_K)))
        for number, part in enumerate(parts, start=1)
    ]
    best: dict[tuple[str, int], Hit] = {}
    for search in searches:
        for hit in search.hits:
            key = (hit.source, hit.chunk_index)
            if key not in best or hit.distance < best[key].distance:
                best[key] = hit

    logger.info("ask split into %d parts, %d chunks", len(parts), len(best))
    return Retrieval(parts, searches, sorted(best.values(), key=lambda hit: hit.distance))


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
        "A question can have several parts, and the facts for them can be in different excerpts. "
        "Combine facts from different excerpts in one answer, and give the "
        "file name of each excerpt you used in parentheses next to the fact it supports.\n"
        "If the excerpts, taken together, do not contain what is needed to answer "
        "every part of the question, reply with exactly this sentence "
        f"and nothing else: {REFUSAL}\n"
        "\n"
        f"Excerpts:\n\n{excerpts}\n"
        "\n"
        f"Question: {question}"
    )


def prepare_question(
    question: str,
    user: str,
    k: int,
    *,
    retrieve: Retriever,
    on_retrieval: OnRetrieval | None = None,
) -> list[Hit]:
    """Search the user's chunks and drop the ones that are too far away.

    The returned chunks are what the model is allowed to answer from. An empty
    list means the question is refused, and nothing calls the model. This is
    the whole gate, and it runs before any model call, so a question the
    documents do not cover comes back without the wait.
    """
    retrieval = retrieve_chunks(question, user, k, retrieve)
    if on_retrieval is not None:
        on_retrieval(retrieval)
    close = [hit for hit in retrieval.hits if hit.distance <= MAX_DISTANCE]
    if not close:
        best = min((hit.distance for hit in retrieval.hits), default=None)
        logger.info("ask refused retrieved=%d best_distance=%s", len(retrieval.hits), best)
    return close


def citations(hits: list[Hit]) -> list[Citation]:
    """The chunks an answer was built from, in the shape the response reports them."""
    return [
        Citation(
            source=hit.source,
            chunk_index=hit.chunk_index,
            distance=hit.distance,
            content=hit.content,
        )
        for hit in hits
    ]


def answer_question(
    question: str,
    user: str,
    k: int,
    *,
    retrieve: Retriever,
    provider: LLMProvider,
    on_retrieval: OnRetrieval | None = None,
) -> AskResponse:
    """Retrieve the user's chunks, refuse if none are close, else answer from them.

    on_retrieval, if given, is called with what retrieval found before the
    distance check and the model call, so a caller can look at it either way.
    """
    close = prepare_question(question, user, k, retrieve=retrieve, on_retrieval=on_retrieval)
    if not close:
        return refusal()

    answer = validate_reply(provider.complete(build_prompt(question, close)))
    if answer == REFUSAL:
        # The model looked at the excerpts and found nothing to answer with.
        logger.info("ask refused by the model chunks=%d", len(close))
        return refusal()

    best_distance = min(hit.distance for hit in close)
    logger.info("ask answered chunks=%d best_distance=%.4f", len(close), best_distance)
    return AskResponse(answer=answer, sources=citations(close), grounded=True)
