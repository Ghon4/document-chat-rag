from fastapi.testclient import TestClient

from python_ai.chat import build_mock_reply
from python_ai.main import app

client = TestClient(app)


def test_valid_message_returns_exact_mock_reply() -> None:
    message = "Hello there"
    response = client.post("/chat", json={"message": message})

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply(message),
        "source": "mock",
    }


def test_empty_string_message_returns_422() -> None:
    response = client.post("/chat", json={"message": ""})

    assert response.status_code == 422


def test_whitespace_only_message_returns_422() -> None:
    response = client.post("/chat", json={"message": "   "})

    assert response.status_code == 422


def test_message_with_surrounding_whitespace_is_stripped() -> None:
    response = client.post("/chat", json={"message": " hi "})

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply("hi"),
        "source": "mock",
    }


def test_oversized_message_returns_422() -> None:
    response = client.post("/chat", json={"message": "x" * 2001})

    assert response.status_code == 422


def test_missing_message_returns_422() -> None:
    response = client.post("/chat", json={})

    assert response.status_code == 422


def test_fail_query_returns_500() -> None:
    response = client.post("/chat?fail=true", json={"message": "boom"})

    assert response.status_code == 500
    assert response.json()["detail"] == "Simulated server failure"
