from fastapi.testclient import TestClient

from python_ai.main import app

client = TestClient(app)


def test_valid_message_returns_mock_reply() -> None:
    response = client.post("/chat", json={"message": "Hello there"})

    assert response.status_code == 200
    data = response.json()
    assert isinstance(data["reply"], str)
    assert data["reply"]
    assert data["source"] == "mock"


def test_blank_message_returns_422() -> None:
    response = client.post("/chat", json={"message": "   "})

    assert response.status_code == 422


def test_oversized_message_returns_422() -> None:
    response = client.post("/chat", json={"message": "x" * 2001})

    assert response.status_code == 422


def test_response_fields_and_types() -> None:
    response = client.post("/chat", json={"message": "typed fields"})

    assert response.status_code == 200
    data = response.json()
    assert set(data.keys()) == {"reply", "source"}
    assert isinstance(data["reply"], str)
    assert isinstance(data["source"], str)


def test_mock_source_label() -> None:
    response = client.post("/chat", json={"message": "check source"})

    assert response.status_code == 200
    assert response.json()["source"] == "mock"


def test_missing_message_returns_422() -> None:
    response = client.post("/chat", json={})

    assert response.status_code == 422
