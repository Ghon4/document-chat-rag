from collections.abc import Sequence

import pytest

from python_ai.search import Hit, format_hit, search
from python_ai.store import vector_literal

# --- search --------------------------------------------------------------------


class FakeSearchStore:
    def __init__(self, hits: list[Hit]) -> None:
        self.hits = hits
        self.calls: list[tuple[list[float], int, str]] = []

    def search(self, vector: Sequence[float], k: int, owner: str) -> list[Hit]:
        self.calls.append((list(vector), k, owner))
        return self.hits[:k]


HITS = [
    Hit(source="a.md", chunk_index=0, content="closest", distance=0.1),
    Hit(source="b.md", chunk_index=4, content="next", distance=0.2),
    Hit(source="a.md", chunk_index=1, content="far", distance=0.9),
]


def test_the_query_is_embedded_once_and_the_vector_goes_to_the_store() -> None:
    store = FakeSearchStore(HITS)
    asked: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        asked.append(texts)
        return [[0.25, 0.75]]

    hits = search(store, embed, "how do I test?", k=2, owner="alice")

    assert asked == [["how do I test?"]]
    assert store.calls == [([0.25, 0.75], 2, "alice")]
    assert hits == HITS[:2]


def test_k_defaults_to_five() -> None:
    store = FakeSearchStore(HITS)

    search(store, lambda texts: [[1.0]], "query", owner="alice")

    assert store.calls[0][1] == 5


@pytest.mark.parametrize("query", ["", "   ", "\n"])
def test_a_blank_query_is_rejected_before_any_embedding(query: str) -> None:
    def embed(texts: list[str]) -> list[list[float]]:
        raise AssertionError("should not be called")

    with pytest.raises(ValueError):
        search(FakeSearchStore(HITS), embed, query, owner="alice")


def test_the_owner_is_always_passed_on_to_the_store() -> None:
    store = FakeSearchStore(HITS)

    search(store, lambda texts: [[1.0]], "query", owner="alice")
    search(store, lambda texts: [[1.0]], "query", owner="bob")

    assert [call[2] for call in store.calls] == ["alice", "bob"]


@pytest.mark.parametrize("owner", ["", "   "])
def test_a_blank_owner_is_rejected_before_any_embedding(owner: str) -> None:
    def embed(texts: list[str]) -> list[list[float]]:
        raise AssertionError("should not be called")

    with pytest.raises(ValueError):
        search(FakeSearchStore(HITS), embed, "query", owner=owner)


@pytest.mark.parametrize("k", [0, -1])
def test_k_must_be_positive(k: int) -> None:
    with pytest.raises(ValueError):
        search(FakeSearchStore(HITS), lambda texts: [[1.0]], "query", k=k, owner="alice")


# --- printing ------------------------------------------------------------------


def test_a_hit_is_one_plain_line() -> None:
    hit = Hit(
        source="pytest-fixtures.md",
        chunk_index=12,
        content="Fixtures are\n\nfunctions   that\tprovide data.",
        distance=0.123456,
    )

    assert format_hit(hit) == (
        "0.1235  pytest-fixtures.md#12  Fixtures are functions that provide data."
    )


def test_long_content_is_shortened() -> None:
    hit = Hit(source="a.md", chunk_index=0, content="word " * 200, distance=0.5)

    line = format_hit(hit)

    assert "\n" not in line
    assert line.endswith("...")
    assert len(line) < 250


# --- vector text ---------------------------------------------------------------


def test_vector_literal_is_pgvector_text() -> None:
    assert vector_literal([0.5, -1.0, 2e-05]) == "[0.5,-1.0,2e-05]"


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_vector_literal_rejects_values_postgres_cannot_store(bad: float) -> None:
    with pytest.raises(ValueError):
        vector_literal([0.1, bad])
