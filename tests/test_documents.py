from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from fakes import MockReplyProvider
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import LLMProvider
from python_ai.main import get_document_lister
from python_ai.schemas import DocumentInfo

ClientFor = Callable[[LLMProvider], TestClient]

NOTES = DocumentInfo(source="notes.md", chunks=3)
GUIDE = DocumentInfo(source="uv-projects.md", chunks=5)


class FakeLister:
    """Stands in for the database query and records who it was asked for."""

    def __init__(self, documents: list[DocumentInfo] | Exception) -> None:
        self.documents = documents
        self.calls: list[str] = []

    def __call__(self, user: str) -> list[DocumentInfo]:
        self.calls.append(user)
        if isinstance(self.documents, Exception):
            raise self.documents
        return self.documents


def documents_client(client_for: ClientFor, lister: FakeLister) -> TestClient:
    client = client_for(MockReplyProvider())
    client.app.dependency_overrides[get_document_lister] = lambda: lister  # type: ignore[attr-defined]
    return client


def test_the_response_lists_each_file_with_its_chunk_count(client_for: ClientFor) -> None:
    client = documents_client(client_for, FakeLister([NOTES, GUIDE]))

    response = client.get("/documents", params={"user": "alice"})

    assert response.status_code == 200
    assert response.json() == {
        "documents": [
            {"source": "notes.md", "chunks": 3},
            {"source": "uv-projects.md", "chunks": 5},
        ],
    }


def test_a_user_with_no_documents_gets_an_empty_list(client_for: ClientFor) -> None:
    client = documents_client(client_for, FakeLister([]))

    response = client.get("/documents", params={"user": "nobody"})

    assert response.status_code == 200
    assert response.json() == {"documents": []}


def test_the_query_is_made_for_the_requesting_user_only(client_for: ClientFor) -> None:
    lister = FakeLister([NOTES])
    client = documents_client(client_for, lister)

    client.get("/documents", params={"user": "alice"})
    client.get("/documents", params={"user": "  bob "})

    assert lister.calls == ["alice", "bob"]


@pytest.mark.parametrize(
    "params",
    [
        {},
        {"user": ""},
        {"user": "   "},
        {"user": "u" * 101},
    ],
    ids=["no user", "empty user", "blank user", "user too long"],
)
def test_a_bad_user_is_a_422_and_nothing_is_queried(client_for: ClientFor, params: dict[str, Any]) -> None:
    lister = FakeLister([NOTES])
    client = documents_client(client_for, lister)

    response = client.get("/documents", params=params)

    assert response.status_code == 422
    assert lister.calls == []


@pytest.mark.parametrize(
    "error",
    [
        MissingDatabaseUrl("DATABASE_URL is not set. Add it to .env."),
        DatabaseUnavailable("Could not connect to the database."),
    ],
)
def test_database_setup_failures_are_a_503_with_their_message(client_for: ClientFor, error: Exception) -> None:
    client = documents_client(client_for, FakeLister(error))

    response = client.get("/documents", params={"user": "alice"})

    assert response.status_code == 503
    assert response.json()["detail"] == str(error)


def test_a_database_error_does_not_leak_its_message(client_for: ClientFor) -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')
    client = documents_client(client_for, FakeLister(error))

    response = client.get("/documents", params={"user": "alice"})

    assert response.status_code == 503
    assert "db.example" not in response.text
