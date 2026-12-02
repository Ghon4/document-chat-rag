from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

DEFAULT_K = 5
SNIPPET_CHARS = 200

Embedder = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class Hit:
    source: str
    chunk_index: int
    content: str
    distance: float


class SearchStore(Protocol):
    def search(self, vector: Sequence[float], k: int) -> list[Hit]:
        """The k chunks closest to the vector by cosine distance, closest first."""


def search(store: SearchStore, embed: Embedder, query: str, k: int = DEFAULT_K) -> list[Hit]:
    if not query.strip():
        raise ValueError("the query is empty")
    if k < 1:
        raise ValueError("k must be at least 1")
    vector = embed([query])[0]
    return store.search(vector, k)


def format_hit(hit: Hit) -> str:
    """One plain line: distance, source#chunk, then the start of the text."""
    snippet = " ".join(hit.content.split())
    if len(snippet) > SNIPPET_CHARS:
        snippet = snippet[:SNIPPET_CHARS].rstrip() + "..."
    return f"{hit.distance:.4f}  {hit.source}#{hit.chunk_index}  {snippet}"
