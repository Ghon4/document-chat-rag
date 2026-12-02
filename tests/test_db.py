from typing import Any

import psycopg
import pytest

from python_ai.db import (
    CONNECT_TIMEOUT_SECONDS,
    DEFAULT_OWNER,
    DatabaseUnavailable,
    MissingDatabaseUrl,
    add_owner_column,
    connect,
    create_agent_tables,
    load_agent_tables,
    load_db_settings,
    load_owner_upgrade,
    load_schema_template,
    probe_dimension,
    render_schema,
)

URL = "postgresql://someone:hunter2-password@db.example/app?sslmode=require"


# --- settings ------------------------------------------------------------------


def test_url_is_read_from_the_environment() -> None:
    assert load_db_settings({"DATABASE_URL": URL}).database_url == URL


def test_url_is_trimmed() -> None:
    assert load_db_settings({"DATABASE_URL": f"  {URL}\n"}).database_url == URL


@pytest.mark.parametrize("env", [{}, {"DATABASE_URL": ""}, {"DATABASE_URL": "   "}])
def test_missing_url_fails_with_a_clear_message(env: dict[str, str]) -> None:
    with pytest.raises(MissingDatabaseUrl) as caught:
        load_db_settings(env)

    message = str(caught.value)
    assert "DATABASE_URL" in message
    assert ".env" in message


def test_repr_does_not_show_the_url() -> None:
    assert "hunter2-password" not in repr(load_db_settings({"DATABASE_URL": URL}))


# --- connecting ----------------------------------------------------------------


class FakeConnector:
    """Stands in for psycopg.connect: fails the first `failures` calls."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.connection = object()

    def __call__(self, url: str, **kwargs: Any) -> object:
        self.calls.append((url, kwargs))
        if len(self.calls) <= self.failures:
            raise psycopg.OperationalError(f"could not connect to {url}")
        return self.connection


def test_connect_uses_the_url_and_a_timeout_of_about_fifteen_seconds() -> None:
    connector = FakeConnector()
    sleeps: list[float] = []

    result = connect(load_db_settings({"DATABASE_URL": URL}), connector=connector, sleep=sleeps.append)

    assert result is connector.connection
    assert connector.calls == [(URL, {"connect_timeout": CONNECT_TIMEOUT_SECONDS})]
    assert CONNECT_TIMEOUT_SECONDS == 15
    assert sleeps == []


def test_a_failed_connect_is_retried_once() -> None:
    connector = FakeConnector(failures=1)
    sleeps: list[float] = []

    result = connect(load_db_settings({"DATABASE_URL": URL}), connector=connector, sleep=sleeps.append)

    assert result is connector.connection
    assert len(connector.calls) == 2
    assert len(sleeps) == 1


def test_two_failed_connects_give_up_with_a_clear_message() -> None:
    connector = FakeConnector(failures=5)

    with pytest.raises(DatabaseUnavailable) as caught:
        connect(load_db_settings({"DATABASE_URL": URL}), connector=connector, sleep=lambda _: None)

    assert len(connector.calls) == 2
    message = str(caught.value)
    assert "hunter2-password" not in message
    assert URL not in message
    assert "database" in message.lower()


def test_only_connection_errors_are_retried() -> None:
    def broken(url: str, **kwargs: Any) -> object:
        raise ValueError("not a connection problem")

    with pytest.raises(ValueError):
        connect(load_db_settings({"DATABASE_URL": URL}), connector=broken, sleep=lambda _: None)


# --- schema --------------------------------------------------------------------


def test_schema_template_describes_the_chunks_table() -> None:
    sql = load_schema_template()

    for column in (
        "id",
        "source",
        "chunk_index",
        "content",
        "content_hash",
        "embedding",
        "created_at",
    ):
        assert column in sql
    assert "CREATE TABLE IF NOT EXISTS chunks" in sql
    assert "owner text NOT NULL" in sql
    assert "UNIQUE (owner, source, chunk_index)" in sql


def test_the_owner_default_in_sql_matches_the_one_in_code() -> None:
    expected = f"DEFAULT '{DEFAULT_OWNER}'"

    assert expected in load_schema_template()
    assert expected in load_owner_upgrade()


def test_the_upgrade_adds_the_column_and_widens_the_unique_key() -> None:
    sql = load_owner_upgrade()

    assert "ADD COLUMN owner text NOT NULL" in sql
    assert "DROP CONSTRAINT" in sql
    assert "UNIQUE (owner, source, chunk_index)" in sql


class FakeResult:
    def __init__(self, row: tuple[bool] | None) -> None:
        self._row = row

    def fetchone(self) -> tuple[bool] | None:
        return self._row


class FakeConn:
    """Answers the "is there an owner column" check, then records what else runs."""

    def __init__(self, has_owner: bool) -> None:
        self.has_owner = has_owner
        self.executed: list[str] = []
        self.commits = 0

    def execute(self, sql: str) -> FakeResult:
        self.executed.append(sql)
        return FakeResult((self.has_owner,) if len(self.executed) == 1 else None)

    def commit(self) -> None:
        self.commits += 1


def test_the_upgrade_runs_once_when_the_column_is_missing() -> None:
    conn = FakeConn(has_owner=False)

    assert add_owner_column(conn) is True  # type: ignore[arg-type]

    assert conn.executed[1] == load_owner_upgrade()
    assert len(conn.executed) == 2
    assert conn.commits == 1


def test_the_upgrade_is_skipped_when_the_column_exists() -> None:
    conn = FakeConn(has_owner=True)

    assert add_owner_column(conn) is False  # type: ignore[arg-type]

    assert len(conn.executed) == 1
    assert conn.commits == 0


def test_render_schema_fills_in_the_dimension() -> None:
    sql = render_schema(load_schema_template(), 768)

    assert "vector(768)" in sql
    assert "{{" not in sql


@pytest.mark.parametrize("dimension", [0, -1])
def test_render_schema_rejects_a_bad_dimension(dimension: int) -> None:
    with pytest.raises(ValueError):
        render_schema(load_schema_template(), dimension)


def test_dimension_is_read_from_one_real_embedding() -> None:
    seen: list[list[str]] = []

    def embed(texts: list[str]) -> list[list[float]]:
        seen.append(texts)
        return [[0.1] * 7 for _ in texts]

    assert probe_dimension(embed) == 7
    assert len(seen) == 1
    assert len(seen[0]) == 1


def test_an_empty_embedding_is_not_a_dimension() -> None:
    with pytest.raises(ValueError):
        probe_dimension(lambda texts: [[] for _ in texts])


# --- the agent tables ----------------------------------------------------------


def test_the_agent_tables_sql_defines_proposals_and_the_audit_log() -> None:
    sql = load_agent_tables()

    assert "CREATE TABLE IF NOT EXISTS proposals" in sql
    assert "CREATE TABLE IF NOT EXISTS audit_log" in sql
    # "user" is a reserved word in Postgres, so the column is quoted.
    assert sql.count('"user" text NOT NULL') == 2
    for column in ("proposal jsonb", "decision text", "result jsonb", "error text", "ts timestamptz"):
        assert column in sql
    for status in ("pending", "approved", "rejected", "executed", "failed"):
        assert f"'{status}'" in sql
    for decision in ("proposed", "executed", "rejected", "failed", "refused"):
        assert f"'{decision}'" in sql


def test_the_agent_tables_are_created_when_missing() -> None:
    conn = FakeConn(has_owner=False)

    assert create_agent_tables(conn) is True  # type: ignore[arg-type]

    assert conn.executed[1] == load_agent_tables()
    assert conn.commits == 1


def test_the_agent_tables_are_left_alone_when_both_exist() -> None:
    conn = FakeConn(has_owner=True)

    assert create_agent_tables(conn) is False  # type: ignore[arg-type]

    assert len(conn.executed) == 1
    assert conn.commits == 0
