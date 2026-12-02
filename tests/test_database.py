"""Tests that talk to a real Postgres with pgvector, such as the Neon project.

They are skipped by the default run. To run them, put DATABASE_URL in .env (or
the environment) and run:

    uv run pytest -m database

Every test works inside its own throwaway schema with a tiny vector column, so
the real chunks table is never touched.
"""

import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest

from python_ai.db import connect, load_db_settings, migrate
from python_ai.ingest import IngestSummary, ingest, read_corpus
from python_ai.search import search
from python_ai.settings import read_env_file
from python_ai.store import PgStore

pytestmark = pytest.mark.database

FRUITS = ("apple", "banana", "cherry")


def embed(texts: list[str]) -> list[list[float]]:
    """Four numbers per text: how often each fruit is mentioned, plus a constant."""
    return [[1.0 + text.count(fruit) for fruit in FRUITS] + [0.1] for text in texts]


@pytest.fixture
def conn() -> Iterator[psycopg.Connection]:
    url = os.environ.get("DATABASE_URL") or read_env_file(Path(".env")).get("DATABASE_URL")
    if not url:
        pytest.skip("DATABASE_URL is not set")
    connection = connect(load_db_settings({"DATABASE_URL": url}))
    schema = f"test_{uuid.uuid4().hex[:12]}"
    connection.execute(f"CREATE SCHEMA {schema}")
    connection.execute(f"SET search_path TO {schema}, public")
    connection.commit()
    try:
        yield connection
    finally:
        connection.rollback()
        connection.execute(f"DROP SCHEMA {schema} CASCADE")
        connection.commit()
        connection.close()


def rows(conn: psycopg.Connection) -> list[tuple[str, int, str]]:
    return conn.execute(
        "SELECT source, chunk_index, content_hash FROM chunks ORDER BY source, chunk_index",
    ).fetchall()


def para(word: str) -> str:
    """A paragraph of seven words, long enough that two do not fit in one chunk."""
    return " ".join([word] * 7)


def write(folder: Path, name: str, text: str) -> None:
    (folder / name).write_text(text, encoding="utf-8")


def run_ingest(conn: psycopg.Connection, folder: Path) -> IngestSummary:
    return ingest(read_corpus(folder), PgStore(conn), embed, target=60, overlap=10)


def test_migrate_creates_the_table_once(conn: psycopg.Connection) -> None:
    probes: list[list[str]] = []

    def counting_embed(texts: list[str]) -> list[list[float]]:
        probes.append(texts)
        return embed(texts)

    assert migrate(conn, counting_embed) is True
    assert migrate(conn, counting_embed) is False

    assert len(probes) == 1
    assert rows(conn) == []
    column = conn.execute(
        "SELECT format_type(atttypid, atttypmod) FROM pg_attribute "
        "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'",
    ).fetchone()
    assert column == ("vector(4)",)


def test_ingest_stores_chunks_and_skips_them_the_second_time(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    write(tmp_path, "fruit.md", "\n\n".join(para(fruit) for fruit in FRUITS))

    first = run_ingest(conn, tmp_path)
    stored = rows(conn)
    second = run_ingest(conn, tmp_path)

    assert first.files_seen == 1
    assert first.chunks_written == len(stored) > 1
    assert [(source, index) for source, index, _ in stored] == [
        ("fruit.md", index) for index in range(len(stored))
    ]
    assert len({file_hash for _, _, file_hash in stored}) == 1
    assert second.chunks_written == 0
    assert second.files_skipped == 1
    assert rows(conn) == stored


def test_changed_file_is_replaced_and_deleted_file_is_removed(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    write(tmp_path, "keep.md", f"{para('apple')}\n\n{para('banana')}")
    write(tmp_path, "edit.md", "\n\n".join([para("cherry")] * 3))
    write(tmp_path, "gone.md", para("banana"))
    run_ingest(conn, tmp_path)
    before = {source: file_hash for source, _, file_hash in rows(conn)}

    write(tmp_path, "edit.md", "short")
    (tmp_path / "gone.md").unlink()
    summary = run_ingest(conn, tmp_path)
    after = rows(conn)

    assert summary.files_skipped == 1
    assert summary.files_removed == 1
    assert {source for source, _, _ in after} == {"keep.md", "edit.md"}
    assert [(s, i) for s, i, _ in after if s == "edit.md"] == [("edit.md", 0)]
    new_hashes = {source: file_hash for source, _, file_hash in after}
    assert new_hashes["keep.md"] == before["keep.md"]
    assert new_hashes["edit.md"] != before["edit.md"]


def test_search_returns_the_closest_chunks_first(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    write(tmp_path, "a.md", f"{para('apple')}\n\n{para('banana')}")
    write(tmp_path, "b.md", para("cherry"))
    run_ingest(conn, tmp_path)

    hits = search(PgStore(conn), embed, "cherry", k=3)

    assert len(hits) == 3
    assert hits[0].source == "b.md"
    assert "cherry" in hits[0].content
    assert [hit.distance for hit in hits] == sorted(hit.distance for hit in hits)
    assert 0 <= hits[0].distance < 0.2


def test_search_respects_k(conn: psycopg.Connection, tmp_path: Path) -> None:
    migrate(conn, embed)
    write(tmp_path, "a.md", "\n\n".join(para(fruit) for fruit in FRUITS))
    run_ingest(conn, tmp_path)

    assert len(search(PgStore(conn), embed, "apple", k=1)) == 1
