from collections.abc import Callable
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from fakes import FakeProvider
from python_ai.ask import (
    MAX_DISTANCE,
    MAX_PARTS,
    MIN_PART_WORDS,
    PART_K,
    REFUSAL,
    Retrieval,
    answer_question,
    build_prompt,
    retrieve_chunks,
    split_question,
)
from python_ai.db import DatabaseUnavailable, MissingDatabaseUrl
from python_ai.llm import (
    LLMProvider,
    ProviderError,
    ProviderNotConfigured,
    ProviderRateLimited,
    ProviderTimeout,
)
from python_ai.main import get_retriever
from python_ai.schemas import AskResponse, Citation
from python_ai.search import Hit

ClientFor = Callable[[LLMProvider], TestClient]

CLOSE = Hit("pytest-fixtures.md", 3, "A fixture is a function that provides test data.", 0.31)
NEXT = Hit("pytest-fixtures.md", 4, "Fixtures can be shared through conftest.py.", 0.42)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", 0.83)


class FakeRetriever:
    """Stands in for the database search and records how it was called."""

    def __init__(self, hits: list[Hit] | Exception) -> None:
        self.hits = hits
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, question: str, user: str, k: int) -> list[Hit]:
        self.calls.append((question, user, k))
        if isinstance(self.hits, Exception):
            raise self.hits
        return self.hits


def ask_client(
    client_for: ClientFor,
    provider: LLMProvider,
    retriever: FakeRetriever,
) -> TestClient:
    client = client_for(provider)
    client.app.dependency_overrides[get_retriever] = lambda: retriever  # type: ignore[attr-defined]
    return client


def body(**changes: Any) -> dict[str, Any]:
    return {"question": "What is a fixture?", "user": "alice"} | changes


# --- the refusal path never touches the model ----------------------------------


def test_the_threshold_is_one_named_constant_set_to_point_six() -> None:
    assert MAX_DISTANCE == 0.6


def test_the_refusal_line_is_fixed() -> None:
    assert REFUSAL == "I do not have that in the ingested documents."


def test_a_best_distance_over_the_threshold_refuses_without_a_model_call() -> None:
    provider = FakeProvider("should never be used")
    hits = [Hit("a.md", 0, "text", MAX_DISTANCE + 0.01), FAR]

    response = answer_question("What is a fixture?", "alice", 5, retrieve=lambda q, u, k: hits, provider=provider)

    assert response == AskResponse(answer=REFUSAL, sources=[], grounded=False)
    assert provider.messages == []


def test_nothing_retrieved_refuses_without_a_model_call() -> None:
    provider = FakeProvider("should never be used")

    response = answer_question("What is a fixture?", "alice", 5, retrieve=lambda q, u, k: [], provider=provider)

    assert response == AskResponse(answer=REFUSAL, sources=[], grounded=False)
    assert provider.messages == []


def test_a_best_distance_exactly_at_the_threshold_is_still_answered() -> None:
    provider = FakeProvider("An answer.")
    hits = [Hit("a.md", 0, "text", MAX_DISTANCE)]

    response = answer_question("q", "alice", 5, retrieve=lambda q, u, k: hits, provider=provider)

    assert response.grounded is True
    assert len(provider.messages) == 1


def test_the_refusal_over_http_has_the_same_shape(client_for: ClientFor) -> None:
    provider = FakeProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever([FAR]))

    response = client.post("/ask", json=body())

    assert response.status_code == 200
    assert response.json() == {"answer": REFUSAL, "sources": [], "grounded": False}
    assert provider.messages == []


def test_a_model_that_says_it_has_no_answer_is_reported_as_a_refusal() -> None:
    provider = FakeProvider(f"  {REFUSAL}\n")

    response = answer_question("q", "alice", 5, retrieve=lambda q, u, k: [CLOSE], provider=provider)

    assert response == AskResponse(answer=REFUSAL, sources=[], grounded=False)


# --- the prompt ----------------------------------------------------------------


def test_the_prompt_holds_the_question_and_every_chunk_in_order() -> None:
    prompt = build_prompt("What is a fixture?", [CLOSE, NEXT])

    assert "What is a fixture?" in prompt
    assert CLOSE.content in prompt
    assert NEXT.content in prompt
    assert prompt.index(CLOSE.content) < prompt.index(NEXT.content)
    assert "pytest-fixtures.md" in prompt


def test_the_prompt_tells_the_model_to_answer_only_from_the_chunks() -> None:
    prompt = build_prompt("What is a fixture?", [CLOSE])

    assert "Answer using only the excerpts below." in prompt
    assert "Do not use outside knowledge." in prompt
    assert "plain language" in prompt
    assert REFUSAL in prompt


def test_the_prompt_lets_facts_from_different_excerpts_be_combined_and_names_the_files() -> None:
    prompt = build_prompt("What is a fixture?", [CLOSE])

    assert "different excerpts" in prompt
    assert "Combine" in prompt
    assert "file name of each excerpt you used" in prompt


def test_the_prompt_still_refuses_unless_the_excerpts_cover_every_part_of_the_question() -> None:
    prompt = build_prompt("What is a fixture?", [CLOSE])

    assert "every part of the question" in prompt
    assert f"reply with exactly this sentence and nothing else: {REFUSAL}" in prompt
    assert "Do not use outside knowledge." in prompt


def test_the_excerpts_come_before_the_question() -> None:
    prompt = build_prompt("What is a fixture?", [CLOSE])

    assert prompt.index(CLOSE.content) < prompt.index("What is a fixture?")


def test_the_prompt_is_what_the_model_receives() -> None:
    provider = FakeProvider("A fixture provides test data.")

    answer_question("What is a fixture?", "alice", 5, retrieve=lambda q, u, k: [CLOSE, NEXT], provider=provider)

    assert provider.messages == [build_prompt("What is a fixture?", [CLOSE, NEXT])]


# --- citations -----------------------------------------------------------------


def test_a_grounded_answer_cites_the_chunks_it_was_built_from() -> None:
    provider = FakeProvider("A fixture provides test data.")

    response = answer_question("q", "alice", 5, retrieve=lambda q, u, k: [CLOSE, NEXT], provider=provider)

    assert response == AskResponse(
        answer="A fixture provides test data.",
        sources=[
            Citation(source="pytest-fixtures.md", chunk_index=3, distance=0.31, content=CLOSE.content),
            Citation(source="pytest-fixtures.md", chunk_index=4, distance=0.42, content=NEXT.content),
        ],
        grounded=True,
    )


def test_chunks_over_the_threshold_are_neither_in_the_prompt_nor_cited() -> None:
    provider = FakeProvider("A fixture provides test data.")

    response = answer_question("q", "alice", 5, retrieve=lambda q, u, k: [CLOSE, FAR], provider=provider)

    assert [(c.source, c.chunk_index) for c in response.sources] == [("pytest-fixtures.md", 3)]
    assert FAR.content not in provider.messages[0]


def test_the_response_json_has_a_stable_shape(client_for: ClientFor) -> None:
    client = ask_client(client_for, FakeProvider("  A fixture provides test data.  "), FakeRetriever([CLOSE]))

    response = client.post("/ask", json=body())

    assert response.status_code == 200
    assert response.json() == {
        "answer": "A fixture provides test data.",
        "sources": [
            {
                "source": "pytest-fixtures.md",
                "chunk_index": 3,
                "distance": 0.31,
                "content": "A fixture is a function that provides test data.",
            },
        ],
        "grounded": True,
    }


# --- who is asking -------------------------------------------------------------


def test_retrieval_is_called_with_the_requesting_user_and_k(client_for: ClientFor) -> None:
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, FakeProvider("ok"), retriever)

    client.post("/ask", json=body(user="alice", k=3))
    client.post("/ask", json=body(user="bob", question="Another one?"))

    assert retriever.calls == [
        ("What is a fixture?", "alice", 3),
        ("Another one?", "bob", 5),
    ]


def test_question_and_user_are_trimmed(client_for: ClientFor) -> None:
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, FakeProvider("ok"), retriever)

    client.post("/ask", json=body(question="  What is a fixture? \n", user="  alice "))

    assert retriever.calls == [("What is a fixture?", "alice", 5)]


# --- request validation --------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        {"user": "alice"},
        {"question": "What is a fixture?"},
        {"question": "", "user": "alice"},
        {"question": "   ", "user": "alice"},
        {"question": "What is a fixture?", "user": ""},
        {"question": "What is a fixture?", "user": "  "},
        {"question": "x" * 2001, "user": "alice"},
        {"question": "What is a fixture?", "user": "u" * 101},
        {"question": "What is a fixture?", "user": "alice", "k": 0},
        {"question": "What is a fixture?", "user": "alice", "k": 21},
        {"question": "What is a fixture?", "user": "alice", "k": "many"},
        {"question": "What is a fixture?", "user": "alice", "k": None},
    ],
    ids=[
        "no question",
        "no user",
        "empty question",
        "blank question",
        "empty user",
        "blank user",
        "question too long",
        "user too long",
        "k is zero",
        "k too large",
        "k is text",
        "k is null",
    ],
)
def test_a_bad_request_is_a_422_and_nothing_runs(client_for: ClientFor, payload: dict[str, Any]) -> None:
    provider = FakeProvider("should never be used")
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, provider, retriever)

    response = client.post("/ask", json=payload)

    assert response.status_code == 422
    assert retriever.calls == []
    assert provider.messages == []


def test_k_is_optional_and_the_largest_allowed_value_works(client_for: ClientFor) -> None:
    retriever = FakeRetriever([CLOSE])
    client = ask_client(client_for, FakeProvider("ok"), retriever)

    assert client.post("/ask", json=body()).status_code == 200
    assert client.post("/ask", json=body(k=20)).status_code == 200
    assert [call[2] for call in retriever.calls] == [5, 20]


# --- failures ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (ProviderNotConfigured("The language model is not configured."), 503),
        (ProviderTimeout("The language model took too long to answer."), 504),
        (ProviderError("The language model returned an unreadable reply."), 502),
    ],
)
def test_model_failures_use_the_same_statuses_as_chat(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    client = ask_client(client_for, FakeProvider(error=error), FakeRetriever([CLOSE]))

    response = client.post("/ask", json=body())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)


@pytest.mark.parametrize("reply", ["", "   "])
def test_an_empty_model_reply_is_a_502(client_for: ClientFor, reply: str) -> None:
    client = ask_client(client_for, FakeProvider(reply), FakeRetriever([CLOSE]))

    assert client.post("/ask", json=body()).status_code == 502


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (MissingDatabaseUrl("DATABASE_URL is not set. Add it to .env."), 503),
        (DatabaseUnavailable("Could not connect to the database."), 503),
        (ProviderError("The language model is rate limited right now. Try again soon."), 502),
        (ProviderTimeout("The language model took too long to answer."), 504),
    ],
)
def test_retrieval_failures_are_reported_and_the_model_is_not_called(
    client_for: ClientFor,
    error: Exception,
    status: int,
) -> None:
    provider = FakeProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever(error))

    response = client.post("/ask", json=body())

    assert response.status_code == status
    assert response.json()["detail"] == str(error)
    assert provider.messages == []


def test_a_database_error_does_not_leak_its_message(client_for: ClientFor) -> None:
    error = psycopg.errors.UndefinedTable('relation "chunks" does not exist at host db.example')
    client = ask_client(client_for, FakeProvider("ok"), FakeRetriever(error))

    response = client.post("/ask", json=body())

    assert response.status_code == 503
    assert "db.example" not in response.text


# --- questions with several parts ----------------------------------------------

BODY_MODEL = (
    "In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields?"
)
BODY_PART = "In FastAPI, how do I declare a request body model"
RULE_PART = "add my own validation rule to one of its fields"

BODY_CHUNK = Hit("fastapi-request-body.md", 2, "Declare the body as a model that inherits from BaseModel.", 0.35)
RULE_CHUNK = Hit("pydantic-validators.md", 5, "A field validator adds your own rule to one field.", 0.41)
OTHER_CHUNK = Hit("pydantic-models.md", 9, "Models are classes that inherit from BaseModel.", 0.45)


class ByQuery:
    """A retriever that answers by the exact query text and records every call."""

    def __init__(self, table: dict[str, list[Hit]]) -> None:
        self.table = table
        self.calls: list[tuple[str, str, int]] = []

    def __call__(self, question: str, user: str, k: int) -> list[Hit]:
        self.calls.append((question, user, k))
        return self.table.get(question, [])


@pytest.mark.parametrize(
    ("question", "parts"),
    [
        (BODY_MODEL, [BODY_PART, RULE_PART]),
        (
            "How do I parametrize a pytest fixture, and how do I share one fixture instance across the whole test session?",
            ["How do I parametrize a pytest fixture", "how do I share one fixture instance across the whole test session"],
        ),
        (
            "How do I make a Pydantic model immutable and also reject fields it does not define?",
            ["How do I make a Pydantic model immutable", "reject fields it does not define"],
        ),
        (
            "How do I install uv on Windows; how do I upgrade it afterwards to the newest release?",
            ["How do I install uv on Windows", "how do I upgrade it afterwards to the newest release"],
        ),
        (
            "What is the difference between before and after field validators, and how do I raise an error from one?",
            [
                "What is the difference between before and after field validators",
                "how do I raise an error from one",
            ],
        ),
    ],
    ids=["verb after and", "comma and", "and also", "semicolon", "inner and is not a split"],
)
def test_a_question_with_two_parts_is_split_at_the_joint(question: str, parts: list[str]) -> None:
    assert split_question(question) == parts


@pytest.mark.parametrize(
    "question",
    [
        "What is a fixture?",
        "Can a FastAPI endpoint take a request body together with path and query parameters?",
        "What is the difference between before and after field validators in Pydantic?",
        "How do I add and remove a dependency?",
        "How do I install uv on Windows and",
        "   ",
    ],
    ids=["one clause", "short right side", "and between two words", "short both sides", "dangling and", "blank"],
)
def test_a_question_that_is_one_thing_is_not_split(question: str) -> None:
    assert split_question(question) == [" ".join(question.split()).rstrip("?").strip()]


def test_the_split_ignores_case_extra_spaces_and_the_question_mark() -> None:
    parts = split_question("  How do I make a   Pydantic model immutable AND ALSO reject fields it does not define?  ")

    assert parts == ["How do I make a Pydantic model immutable", "reject fields it does not define"]


def test_a_part_must_have_enough_words_on_both_sides() -> None:
    assert MIN_PART_WORDS == 6
    five = "one two three four five"
    six = "one two three four five six"

    assert len(split_question(f"{six} and {five}")) == 1
    assert len(split_question(f"{five} and {six}")) == 1
    assert len(split_question(f"{six} and {six}")) == 2


def test_a_question_is_split_into_at_most_the_allowed_number_of_parts() -> None:
    clause = "how do I do something useful today"
    question = ", and ".join([clause] * 6)

    parts = split_question(question)

    assert MAX_PARTS == 3
    assert len(parts) == MAX_PARTS
    assert parts[0] == clause
    assert parts[-1].count(clause) == 4


def test_a_one_part_question_is_retrieved_once_like_before() -> None:
    retriever = ByQuery({"What is a fixture?": [CLOSE]})

    answer_question("What is a fixture?", "alice", 5, retrieve=retriever, provider=FakeProvider("ok"))

    assert retriever.calls == [("What is a fixture?", "alice", 5)]


def test_a_question_with_two_parts_is_retrieved_whole_and_then_per_part_for_the_same_user() -> None:
    retriever = ByQuery({BODY_MODEL: [BODY_CHUNK], BODY_PART: [BODY_CHUNK], RULE_PART: [RULE_CHUNK]})

    answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=FakeProvider("ok"))

    assert retriever.calls == [
        (BODY_MODEL, "alice", 5),
        (BODY_PART, "alice", PART_K),
        (RULE_PART, "alice", PART_K),
    ]


def test_a_part_never_asks_for_more_chunks_than_the_request_allows() -> None:
    retriever = ByQuery({})

    answer_question(BODY_MODEL, "alice", 2, retrieve=retriever, provider=FakeProvider("ok"))

    assert [call[2] for call in retriever.calls] == [2, 2, 2]


def test_a_chunk_only_one_part_finds_reaches_the_model_and_the_citations() -> None:
    # The whole question only finds the body chunk. Before parts were searched on
    # their own, the model never saw the validator chunk and refused.
    retriever = ByQuery({BODY_MODEL: [BODY_CHUNK, OTHER_CHUNK], RULE_PART: [RULE_CHUNK]})
    provider = FakeProvider("Declare a model, then add a field validator.")

    response = answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=provider)

    assert RULE_CHUNK.content in provider.messages[0]
    assert BODY_CHUNK.content in provider.messages[0]
    assert response.grounded is True
    assert {(c.source, c.chunk_index) for c in response.sources} == {
        ("fastapi-request-body.md", 2),
        ("pydantic-models.md", 9),
        ("pydantic-validators.md", 5),
    }


def test_a_chunk_found_by_several_searches_is_used_once_with_its_closest_distance() -> None:
    closer = Hit(BODY_CHUNK.source, BODY_CHUNK.chunk_index, BODY_CHUNK.content, 0.2)
    retriever = ByQuery({BODY_MODEL: [BODY_CHUNK], BODY_PART: [closer], RULE_PART: [BODY_CHUNK]})
    provider = FakeProvider("ok")

    response = answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=provider)

    assert [(c.source, c.chunk_index, c.distance) for c in response.sources] == [
        ("fastapi-request-body.md", 2, 0.2),
    ]
    assert provider.messages[0].count(BODY_CHUNK.content) == 1


def test_the_chunks_are_given_to_the_model_closest_first() -> None:
    retriever = ByQuery({BODY_MODEL: [OTHER_CHUNK], RULE_PART: [RULE_CHUNK], BODY_PART: [BODY_CHUNK]})

    response = answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=FakeProvider("ok"))

    assert [c.distance for c in response.sources] == [0.35, 0.41, 0.45]


def test_a_part_that_finds_only_far_chunks_adds_nothing() -> None:
    far = Hit("uv-projects.md", 0, "Unrelated.", MAX_DISTANCE + 0.1)
    retriever = ByQuery({BODY_MODEL: [BODY_CHUNK], RULE_PART: [far]})
    provider = FakeProvider("ok")

    response = answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=provider)

    assert [c.source for c in response.sources] == ["fastapi-request-body.md"]
    assert far.content not in provider.messages[0]


def test_a_question_with_parts_is_still_refused_when_nothing_is_close() -> None:
    far = Hit("uv-projects.md", 0, "Unrelated.", MAX_DISTANCE + 0.1)
    retriever = ByQuery({BODY_MODEL: [far], BODY_PART: [far], RULE_PART: [far]})
    provider = FakeProvider("should never be used")

    response = answer_question(BODY_MODEL, "alice", 5, retrieve=retriever, provider=provider)

    assert response == AskResponse(answer=REFUSAL, sources=[], grounded=False)
    assert provider.messages == []


def test_a_failure_while_searching_a_part_is_not_swallowed() -> None:
    def retrieve(question: str, user: str, k: int) -> list[Hit]:
        if question == RULE_PART:
            raise ProviderTimeout("The language model took too long to answer.")
        return [BODY_CHUNK]

    with pytest.raises(ProviderTimeout):
        answer_question(BODY_MODEL, "alice", 5, retrieve=retrieve, provider=FakeProvider("ok"))


# --- seeing what was retrieved -------------------------------------------------


def test_the_retrieval_records_each_search_with_its_label_and_the_merged_chunks() -> None:
    closer = Hit(BODY_CHUNK.source, BODY_CHUNK.chunk_index, BODY_CHUNK.content, 0.2)
    retriever = ByQuery({BODY_MODEL: [BODY_CHUNK, OTHER_CHUNK], BODY_PART: [closer], RULE_PART: [RULE_CHUNK]})

    found = retrieve_chunks(BODY_MODEL, "alice", 5, retriever)

    assert found.parts == [BODY_PART, RULE_PART]
    assert [(s.label, s.text, s.hits) for s in found.searches] == [
        ("whole question", BODY_MODEL, [BODY_CHUNK, OTHER_CHUNK]),
        ("part 1", BODY_PART, [closer]),
        ("part 2", RULE_PART, [RULE_CHUNK]),
    ]
    assert found.hits == [closer, RULE_CHUNK, OTHER_CHUNK]


def test_a_question_that_is_not_split_has_one_search_and_no_parts() -> None:
    retriever = ByQuery({"What is a fixture?": [CLOSE]})

    found = retrieve_chunks("What is a fixture?", "alice", 5, retriever)

    assert found.parts == ["What is a fixture"]
    assert [s.label for s in found.searches] == ["whole question"]
    assert found.hits == [CLOSE]


def test_the_retrieval_is_reported_to_the_caller_even_when_the_question_is_refused() -> None:
    seen: list[Retrieval] = []
    retriever = ByQuery({BODY_MODEL: [FAR]})

    response = answer_question(
        BODY_MODEL, "alice", 5, retrieve=retriever, provider=FakeProvider("unused"), on_retrieval=seen.append
    )

    assert response.grounded is False
    assert len(seen) == 1
    assert seen[0].hits == [FAR]


def test_the_retrieval_is_reported_before_the_model_is_called() -> None:
    order: list[str] = []

    class Recording(FakeProvider):
        def complete(self, message: str) -> str:
            order.append("model")
            return super().complete(message)

    answer_question(
        BODY_MODEL,
        "alice",
        5,
        retrieve=ByQuery({BODY_MODEL: [BODY_CHUNK]}),
        provider=Recording("ok"),
        on_retrieval=lambda found: order.append("retrieval"),
    )

    assert order == ["retrieval", "model"]


def test_a_rate_limited_model_is_a_429(client_for: ClientFor) -> None:
    message = "The language model is rate limited right now. Try again soon."
    provider = FakeProvider("should never be used")
    client = ask_client(client_for, provider, FakeRetriever(ProviderRateLimited(message)))

    response = client.post("/ask", json=body())

    assert response.status_code == 429
    assert response.json()["detail"] == message
