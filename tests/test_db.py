from typing import Any

import psycopg
import pytest

from python_ai.db import (
    CONNECT_TIMEOUT_SECONDS,
    DatabaseUnavailable,
    MissingDatabaseUrl,
    connect,
    load_db_settings,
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
    assert "UNIQUE (source, chunk_index)" in sql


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
