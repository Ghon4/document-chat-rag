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

from python_ai.audit import PgAuditLog
from python_ai.db import DEFAULT_OWNER, add_owner_column, connect, create_agent_tables, load_db_settings, migrate
from python_ai.policy import PolicyViolation
from python_ai.proposals import PgProposalStore, ProposalNotFound
from python_ai.schemas import ActionProposal, IssueResult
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


def run_ingest(conn: psycopg.Connection, folder: Path, owner: str = DEFAULT_OWNER) -> IngestSummary:
    return ingest(read_corpus(folder), PgStore(conn), embed, owner=owner, target=60, overlap=10)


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

    hits = search(PgStore(conn), embed, "cherry", k=3, owner=DEFAULT_OWNER)

    assert len(hits) == 3
    assert hits[0].source == "b.md"
    assert "cherry" in hits[0].content
    assert [hit.distance for hit in hits] == sorted(hit.distance for hit in hits)
    assert 0 <= hits[0].distance < 0.2


def test_search_respects_k(conn: psycopg.Connection, tmp_path: Path) -> None:
    migrate(conn, embed)
    write(tmp_path, "a.md", "\n\n".join(para(fruit) for fruit in FRUITS))
    run_ingest(conn, tmp_path)

    assert len(search(PgStore(conn), embed, "apple", k=1, owner=DEFAULT_OWNER)) == 1


# --- owners --------------------------------------------------------------------

OLD_TABLE = """
CREATE TABLE chunks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source text NOT NULL,
    chunk_index integer NOT NULL,
    content text NOT NULL,
    content_hash text NOT NULL,
    embedding vector(4) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, chunk_index)
)
"""


def owners_of(conn: psycopg.Connection) -> set[str]:
    return {owner for (owner,) in conn.execute("SELECT DISTINCT owner FROM chunks").fetchall()}


def test_a_new_table_has_an_owner_column_that_defaults_to_the_default_owner(
    conn: psycopg.Connection,
) -> None:
    migrate(conn, embed)

    conn.execute(
        "INSERT INTO chunks (source, chunk_index, content, content_hash, embedding) "
        "VALUES ('a.md', 0, 'text', 'h', '[1,1,1,1]')",
    )

    assert owners_of(conn) == {DEFAULT_OWNER}
    assert add_owner_column(conn) is False


def test_an_old_table_gets_the_column_and_its_rows_move_to_the_default_owner(
    conn: psycopg.Connection,
) -> None:
    conn.execute(OLD_TABLE)
    conn.execute(
        "INSERT INTO chunks (source, chunk_index, content, content_hash, embedding) "
        "VALUES ('a.md', 0, 'one', 'h', '[1,1,1,1]'), ('a.md', 1, 'two', 'h', '[1,1,1,1]')",
    )
    conn.commit()

    assert add_owner_column(conn) is True
    assert add_owner_column(conn) is False

    assert owners_of(conn) == {DEFAULT_OWNER}
    assert conn.execute("SELECT count(*) FROM chunks").fetchone() == (2,)
    # The unique key now includes the owner: the same file can belong to two owners.
    conn.execute(
        "INSERT INTO chunks (owner, source, chunk_index, content, content_hash, embedding) "
        "VALUES ('alice', 'a.md', 0, 'one', 'h', '[1,1,1,1]')",
    )
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute(
            "INSERT INTO chunks (owner, source, chunk_index, content, content_hash, embedding) "
            "VALUES ('alice', 'a.md', 0, 'again', 'h', '[1,1,1,1]')",
        )


def test_one_owner_never_sees_the_chunks_of_another(conn: psycopg.Connection, tmp_path: Path) -> None:
    migrate(conn, embed)
    alice_folder = tmp_path / "alice"
    bob_folder = tmp_path / "bob"
    alice_folder.mkdir()
    bob_folder.mkdir()
    write(alice_folder, "alice-notes.md", f"{para('apple')}\n\n{para('banana')}")
    write(bob_folder, "bob-notes.md", para("cherry"))
    run_ingest(conn, alice_folder, owner="alice")
    run_ingest(conn, bob_folder, owner="bob")
    store = PgStore(conn)

    # Bob's text is the closest match to "cherry", but Alice must not get it.
    alice_hits = search(store, embed, "cherry", k=10, owner="alice")
    bob_hits = search(store, embed, "cherry", k=10, owner="bob")

    assert alice_hits
    assert {hit.source for hit in alice_hits} == {"alice-notes.md"}
    assert {hit.source for hit in bob_hits} == {"bob-notes.md"}
    assert all("cherry" not in hit.content for hit in alice_hits)


def test_a_user_with_no_chunks_gets_nothing(conn: psycopg.Connection, tmp_path: Path) -> None:
    migrate(conn, embed)
    write(tmp_path, "a.md", para("apple"))
    run_ingest(conn, tmp_path, owner="alice")

    assert search(PgStore(conn), embed, "apple", k=5, owner="nobody") == []


def test_the_same_file_name_can_belong_to_two_owners(conn: psycopg.Connection, tmp_path: Path) -> None:
    migrate(conn, embed)
    alice_folder = tmp_path / "alice"
    bob_folder = tmp_path / "bob"
    alice_folder.mkdir()
    bob_folder.mkdir()
    write(alice_folder, "notes.md", para("apple"))
    write(bob_folder, "notes.md", para("banana"))
    run_ingest(conn, alice_folder, owner="alice")
    run_ingest(conn, bob_folder, owner="bob")
    store = PgStore(conn)

    # Ingesting a file for Bob must neither replace nor skip Alice's copy.
    assert set(store.stored_hashes("alice")) == {"notes.md"}
    assert set(store.stored_hashes("bob")) == {"notes.md"}
    assert "apple" in search(store, embed, "apple", k=1, owner="alice")[0].content
    assert "banana" in search(store, embed, "banana", k=1, owner="bob")[0].content


def test_list_documents_counts_the_chunks_of_each_file_sorted_by_name(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    write(tmp_path, "b.md", "\n\n".join(para(fruit) for fruit in FRUITS))
    write(tmp_path, "a.md", para("apple"))
    run_ingest(conn, tmp_path, owner="alice")
    chunk_counts = {source: count for source, count in rows_by_source(conn)}

    documents = PgStore(conn).list_documents("alice")

    assert [doc.source for doc in documents] == ["a.md", "b.md"]
    assert {doc.source: doc.chunks for doc in documents} == chunk_counts
    assert chunk_counts["b.md"] > 1


def test_list_documents_only_shows_the_requesting_owners_files(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    alice_folder = tmp_path / "alice"
    bob_folder = tmp_path / "bob"
    alice_folder.mkdir()
    bob_folder.mkdir()
    write(alice_folder, "alice-notes.md", para("apple"))
    write(bob_folder, "bob-notes.md", para("cherry"))
    write(bob_folder, "shared-name.md", para("banana"))
    write(alice_folder, "shared-name.md", para("banana"))
    run_ingest(conn, alice_folder, owner="alice")
    run_ingest(conn, bob_folder, owner="bob")
    store = PgStore(conn)

    assert [doc.source for doc in store.list_documents("alice")] == ["alice-notes.md", "shared-name.md"]
    assert [doc.source for doc in store.list_documents("bob")] == ["bob-notes.md", "shared-name.md"]
    assert store.list_documents("nobody") == []


def rows_by_source(conn: psycopg.Connection) -> list[tuple[str, int]]:
    return conn.execute("SELECT source, count(*) FROM chunks GROUP BY source").fetchall()


def test_removing_a_file_for_one_owner_leaves_the_other_owners_copy(
    conn: psycopg.Connection,
    tmp_path: Path,
) -> None:
    migrate(conn, embed)
    write(tmp_path, "notes.md", para("apple"))
    run_ingest(conn, tmp_path, owner="alice")
    run_ingest(conn, tmp_path, owner="bob")
    (tmp_path / "notes.md").unlink()

    summary = run_ingest(conn, tmp_path, owner="alice")

    assert summary.files_removed == 1
    assert PgStore(conn).stored_hashes("alice") == {}
    assert set(PgStore(conn).stored_hashes("bob")) == {"notes.md"}


# --- proposals and the audit log -----------------------------------------------

ISSUE = IssueResult(issue_url="https://github.com/mghon/python-ai/issues/9", issue_number=9)


def a_proposal(title: str = "Mention the eval report") -> ActionProposal:
    return ActionProposal(
        action="create_github_issue",
        repo="mghon/python-ai",
        title=title,
        body="The README does not link to the eval report.",
        rationale="The goal asks for the report to be mentioned.",
    )


def test_create_agent_tables_makes_both_tables_once(conn: psycopg.Connection) -> None:
    assert create_agent_tables(conn) is True
    assert create_agent_tables(conn) is False

    names = {
        name
        for (name,) in conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = current_schema()",
        ).fetchall()
    }
    assert {"proposals", "audit_log"} <= names


def test_a_stored_proposal_reads_back_for_its_owner_only(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)
    store = PgProposalStore(conn)

    saved = store.add("alice", a_proposal())

    assert saved.status == "pending"
    assert store.get("alice", saved.id) == saved
    with pytest.raises(ProposalNotFound):
        store.get("bob", saved.id)
    with pytest.raises(ProposalNotFound):
        store.get("alice", "0" * 32)
    assert store.list_for("bob") == []


def test_the_list_is_oldest_first_and_per_user(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)
    store = PgProposalStore(conn)
    first = store.add("alice", a_proposal("First"))
    store.add("bob", a_proposal("Bobs"))
    second = store.add("alice", a_proposal("Second"))

    assert [saved.id for saved in store.list_for("alice")] == [first.id, second.id]


def test_a_transition_keeps_the_result_and_only_goes_forward(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)
    store = PgProposalStore(conn)
    saved = store.add("alice", a_proposal())

    with pytest.raises(PolicyViolation):
        store.transition("alice", saved.id, "executed")
    store.transition("alice", saved.id, "approved")
    failed = store.transition("alice", saved.id, "failed", error="GitHub did not answer in time.")
    store.transition("alice", saved.id, "approved")
    executed = store.transition("alice", saved.id, "executed", result=ISSUE)

    assert (failed.status, failed.error) == ("failed", "GitHub did not answer in time.")
    assert (executed.status, executed.error, executed.result) == ("executed", None, ISSUE)
    assert store.get("alice", saved.id) == executed
    with pytest.raises(PolicyViolation):
        store.transition("alice", saved.id, "approved")
    with pytest.raises(ProposalNotFound):
        store.transition("bob", saved.id, "rejected")


def test_the_table_refuses_a_status_it_does_not_know(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)
    saved = PgProposalStore(conn).add("alice", a_proposal())

    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("UPDATE proposals SET status = %s WHERE id = %s", ("auto-approved", saved.id))


def test_audit_rows_are_kept_in_order_per_user(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)
    log = PgAuditLog(conn)

    first = log.record("alice", "proposed", proposal={"id": "p1", "title": "T"})
    log.record("bob", "refused", error="The proposed repo is not the configured repository.")
    last = log.record("alice", "executed", proposal={"id": "p1"}, result={"issue_number": 9})

    rows_for_alice = log.list_for("alice")
    assert [entry.decision for entry in rows_for_alice] == ["proposed", "executed"]
    assert rows_for_alice[0].proposal == {"id": "p1", "title": "T"}
    assert rows_for_alice[1].result == {"issue_number": 9}
    assert rows_for_alice[0].error is None
    assert first.id < last.id
    assert first.ts.tzinfo is not None
    assert [entry.decision for entry in log.list_for("bob")] == ["refused"]


def test_the_audit_table_refuses_a_decision_it_does_not_know(conn: psycopg.Connection) -> None:
    create_agent_tables(conn)

    with pytest.raises(psycopg.errors.CheckViolation):
        conn.execute("INSERT INTO audit_log (\"user\", decision) VALUES (%s, %s)", ("alice", "approved-ish"))
