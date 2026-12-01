import pytest
from fastapi.testclient import TestClient

from python_ai.chat import build_mock_reply


def test_valid_message_returns_exact_mock_reply(client: TestClient) -> None:
    message = "Hello there"
    response = client.post("/chat", json={"message": message})

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply(message),
        "source": "mock",
    }


def test_message_with_surrounding_whitespace_is_stripped(client: TestClient) -> None:
    response = client.post("/chat", json={"message": " hi "})

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply("hi"),
        "source": "mock",
    }


@pytest.mark.parametrize(
    ("kwargs",),
    [
        ({"json": {}},),
        ({"json": {"message": None}},),
        ({"json": {"message": 123}},),
        ({"json": {"message": ["a"]}},),
        ({"json": {"message": ""}},),
        ({"json": {"message": "   "}},),
        ({"json": {"message": "x" * 2001}},),
        ({"content": b"", "headers": {"Content-Type": "application/json"}},),
    ],
    ids=[
        "missing_message",
        "null_message",
        "wrong_type_number",
        "wrong_type_list",
        "empty_string",
        "whitespace_only",
        "oversized_2001",
        "no_json_body",
    ],
)
def test_invalid_message_returns_422(
    client: TestClient,
    kwargs: dict[str, object],
) -> None:
    response = client.post("/chat", **kwargs)  # type: ignore[arg-type]

    assert response.status_code == 422


@pytest.mark.parametrize(
    "message",
    ["\t", "\n", "\r\n", " \t\n "],
    ids=["tab", "newline", "crlf", "mixed_whitespace"],
)
def test_tabs_and_newlines_count_as_blank(
    client: TestClient,
    message: str,
) -> None:
    response = client.post("/chat", json={"message": message})

    assert response.status_code == 422


def test_exact_2000_characters_is_accepted(client: TestClient) -> None:
    message = "x" * 2000
    response = client.post("/chat", json={"message": message})

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply(message),
        "source": "mock",
    }


def test_unknown_extra_field_is_ignored(client: TestClient) -> None:
    """Pydantic v2 default is extra='ignore', so unknown fields do not 422."""
    response = client.post(
        "/chat",
        json={"message": "hi", "unexpected": "field"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "reply": build_mock_reply("hi"),
        "source": "mock",
    }


def test_fail_query_returns_500(client: TestClient) -> None:
    response = client.post("/chat?fail=true", json={"message": "boom"})

    assert response.status_code == 500
    assert response.json()["detail"] == "Simulated server failure"


def test_fail_false_behaves_like_no_flag(client: TestClient) -> None:
    message = "ok"
    with_flag = client.post("/chat?fail=false", json={"message": message})
    without_flag = client.post("/chat", json={"message": message})

    assert with_flag.status_code == 200
    assert without_flag.status_code == 200
    assert with_flag.json() == without_flag.json() == {
        "reply": build_mock_reply(message),
        "source": "mock",
    }


def test_cors_preflight_returns_allow_headers(client: TestClient) -> None:
    response = client.options(
        "/chat",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    allow_methods = response.headers["access-control-allow-methods"]
    assert "POST" in allow_methods
    assert "content-type" in response.headers["access-control-allow-headers"].lower()
