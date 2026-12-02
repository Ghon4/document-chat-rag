import math
from collections.abc import Sequence

import psycopg

from python_ai.schemas import DocumentInfo
from python_ai.search import Hit


def vector_literal(values: Sequence[float]) -> str:
    """Text form of a vector as pgvector reads it, for example [0.1,0.2]."""
    numbers = [float(value) for value in values]
    if not all(math.isfinite(number) for number in numbers):
        raise ValueError("a vector can only hold finite numbers")
    return "[" + ",".join(repr(number) for number in numbers) + "]"


class PgStore:
    """The chunks table in Postgres with pgvector.

    Every method works on one owner's chunks only, so the owner is passed to
    each call rather than kept on the store.
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def stored_hashes(self, owner: str) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT source, min(content_hash) FROM chunks WHERE owner = %s GROUP BY source",
            (owner,),
        ).fetchall()
        self._conn.commit()
        return {source: file_hash for source, file_hash in rows}

    def replace_source(
        self,
        owner: str,
        source: str,
        file_hash: str,
        chunks: Sequence[str],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        rows = [
            (owner, source, index, content, file_hash, vector_literal(vector))
            for index, (content, vector) in enumerate(zip(chunks, vectors))
        ]
        try:
            with self._conn.cursor() as cursor:
                cursor.execute(
                    "DELETE FROM chunks WHERE owner = %s AND source = %s",
                    (owner, source),
                )
                cursor.executemany(
                    "INSERT INTO chunks (owner, source, chunk_index, content, content_hash, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s::vector)",
                    rows,
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def remove_source(self, owner: str, source: str) -> None:
        self._conn.execute(
            "DELETE FROM chunks WHERE owner = %s AND source = %s",
            (owner, source),
        )
        self._conn.commit()

    def list_documents(self, owner: str) -> list[DocumentInfo]:
        """The owner's files with their chunk counts, sorted by file name."""
        rows = self._conn.execute(
            "SELECT source, count(*) FROM chunks WHERE owner = %s GROUP BY source ORDER BY source",
            (owner,),
        ).fetchall()
        self._conn.commit()
        return [DocumentInfo(source=source, chunks=chunks) for source, chunks in rows]

    def search(self, vector: Sequence[float], k: int, owner: str) -> list[Hit]:
        rows = self._conn.execute(
            "SELECT source, chunk_index, content, embedding <=> %(vector)s::vector AS distance "
            "FROM chunks WHERE owner = %(owner)s ORDER BY distance LIMIT %(k)s",
            {"vector": vector_literal(vector), "owner": owner, "k": k},
        ).fetchall()
        self._conn.commit()
        return [Hit(source, chunk_index, content, float(distance)) for source, chunk_index, content, distance in rows]
