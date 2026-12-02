import json
from pathlib import Path
from typing import Any

import pytest

from python_ai.ask import MAX_DISTANCE, refusal
from python_ai.evals import (
    EXPECTED_ANSWERABLE,
    EXPECTED_REFUSALS,
    GROUNDEDNESS_THRESHOLD,
    GoldenQuestion,
    GoldenSetError,
    Outcome,
    load_golden_set,
    overlap,
    run_golden,
    score_outcome,
    summarize,
)
from python_ai.ingest import read_corpus
from python_ai.llm import ProviderError, ProviderNotConfigured, ProviderTimeout
from python_ai.schemas import AskResponse, Citation

ROOT = Path(__file__).parent.parent

SOURCE = "pytest-fixtures.md"
CHUNK = "A fixture is a function that provides test data to a test."


def question(
    text: str = "What is a fixture?",
    expect: str = "answer",
    source: str | None = SOURCE,
    user: str = "public",
) -> GoldenQuestion:
    return GoldenQuestion(question=text, user=user, expect=expect, source=source)  # type: ignore[arg-type]


def answered(answer: str, *chunks: str, source: str = SOURCE) -> AskResponse:
    return AskResponse(
        answer=answer,
        sources=[
            Citation(source=source, chunk_index=index, distance=0.3, content=chunk)
            for index, chunk in enumerate(chunks)
        ],
        grounded=True,
    )


def outcome(
    asked: GoldenQuestion,
    response: AskResponse | None,
    *,
    error: str | None = None,
    latency: float = 1.0,
) -> Outcome:
    return Outcome(question=asked, response=response, error=error, latency_seconds=latency)


# --- the golden set file -------------------------------------------------------


def entries(answerable: int = EXPECTED_ANSWERABLE, refusals: int = EXPECTED_REFUSALS) -> list[dict[str, Any]]:
    answers = [
        {"question": f"Answerable question {n}?", "user": "public", "expect": "answer", "source": SOURCE}
        for n in range(answerable)
    ]
    refuses = [
        {"question": f"Off-corpus question {n}?", "user": "public", "expect": "refuse"}
        for n in range(refusals)
    ]
    return answers + refuses


def write_golden(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "golden.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_set_is_22_answerable_and_9_refused() -> None:
    assert EXPECTED_ANSWERABLE == 22
    assert EXPECTED_REFUSALS == 9


def test_a_valid_file_loads_in_file_order(tmp_path: Path) -> None:
    path = write_golden(tmp_path, {"questions": entries()})

    loaded = load_golden_set(path)

    assert len(loaded) == 31
    assert loaded[0].question == "Answerable question 0?"
    assert loaded[0].expect == "answer"
    assert loaded[0].source == SOURCE
    assert loaded[-1].expect == "refuse"
    assert loaded[-1].source is None


@pytest.mark.parametrize(
    "data",
    [
        entries(),
        {"items": entries()},
        {"questions": "none"},
        {"questions": entries(), "extra": 1},
        {"questions": [{"question": "No other fields?"}] + entries()[1:]},
        {"questions": [dict(entries()[0], surprise=True)] + entries()[1:]},
    ],
    ids=["a bare list", "wrong key", "questions not a list", "extra top-level key", "missing fields", "unknown field"],
)
def test_a_file_with_the_wrong_shape_is_rejected(tmp_path: Path, data: Any) -> None:
    with pytest.raises(GoldenSetError):
        load_golden_set(write_golden(tmp_path, data))


def test_a_file_that_is_not_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "golden.json"
    path.write_text("{ not json", encoding="utf-8")

    with pytest.raises(GoldenSetError, match="not valid JSON"):
        load_golden_set(path)


def test_a_missing_file_is_reported_by_name(tmp_path: Path) -> None:
    with pytest.raises(GoldenSetError, match="nope.json"):
        load_golden_set(tmp_path / "nope.json")


@pytest.mark.parametrize(
    ("answerable", "refusals"),
    [(21, 9), (22, 8), (23, 8), (0, 0), (22, 10)],
)
def test_the_counts_must_match(tmp_path: Path, answerable: int, refusals: int) -> None:
    path = write_golden(tmp_path, {"questions": entries(answerable, refusals)})

    with pytest.raises(GoldenSetError, match="22 answerable and 9"):
        load_golden_set(path)


def test_an_expectation_other_than_answer_or_refuse_is_rejected(tmp_path: Path) -> None:
    data = entries()
    data[0]["expect"] = "maybe"

    with pytest.raises(GoldenSetError):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


def test_an_answerable_question_needs_a_source(tmp_path: Path) -> None:
    data = entries()
    del data[0]["source"]

    with pytest.raises(GoldenSetError, match="source"):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


def test_a_refused_question_must_not_name_a_source(tmp_path: Path) -> None:
    data = entries()
    data[-1]["source"] = SOURCE

    with pytest.raises(GoldenSetError, match="source"):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


@pytest.mark.parametrize("field", ["question", "user", "source"])
def test_blank_text_fields_are_rejected(tmp_path: Path, field: str) -> None:
    data = entries()
    data[0][field] = "   "

    with pytest.raises(GoldenSetError):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


def test_the_same_question_twice_is_rejected(tmp_path: Path) -> None:
    data = entries()
    data[1]["question"] = data[0]["question"]

    with pytest.raises(GoldenSetError, match="twice"):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


def test_a_source_that_is_not_in_the_corpus_is_rejected(tmp_path: Path) -> None:
    path = write_golden(tmp_path, {"questions": entries()})

    with pytest.raises(GoldenSetError, match=SOURCE):
        load_golden_set(path, known_sources={"uv-projects.md"})
    assert len(load_golden_set(path, known_sources={SOURCE})) == 31


def test_the_committed_golden_set_is_valid_and_cites_real_corpus_files() -> None:
    known = {file.name for file in read_corpus(ROOT / "corpus")}

    loaded = load_golden_set(ROOT / "evals" / "golden.json", known_sources=known)

    assert len(loaded) == 31
    assert {item.source for item in loaded if item.source} <= known


# --- overlap -------------------------------------------------------------------


def test_the_threshold_is_one_named_constant_set_to_one_half() -> None:
    assert GROUNDEDNESS_THRESHOLD == 0.5


def test_overlap_is_the_share_of_answer_words_found_in_the_chunks() -> None:
    assert overlap("alpha beta gamma delta", ["alpha beta"]) == 0.5
    assert overlap("alpha beta", ["alpha beta gamma"]) == 1.0
    assert overlap("alpha beta", ["gamma delta"]) == 0.0


def test_overlap_ignores_case_punctuation_and_repeats() -> None:
    assert overlap("Alpha, ALPHA; beta!", ["alpha. BETA"]) == 1.0


def test_overlap_pools_the_words_of_every_cited_chunk() -> None:
    assert overlap("alpha beta", ["alpha", "beta"]) == 1.0


def test_filler_words_do_not_count_toward_overlap() -> None:
    assert overlap("the alpha is a beta", ["alpha beta"]) == 1.0


def test_an_answer_with_no_content_words_has_zero_overlap() -> None:
    assert overlap("the is a of", ["the is a of"]) == 0.0
    assert overlap("", ["alpha"]) == 0.0


# --- scoring one question ------------------------------------------------------


def test_refusing_a_question_that_should_be_refused_is_correct() -> None:
    score = score_outcome(outcome(question("Capital of France?", "refuse", None), refusal()))

    assert score.refusal_ok is True
    assert score.citation_ok is None
    assert score.grounded_ok is None
    assert score.got == "refused"
    assert score.passed is True


def test_answering_a_question_that_should_be_refused_is_a_refusal_failure() -> None:
    response = answered("Paris.", CHUNK)

    score = score_outcome(outcome(question("Capital of France?", "refuse", None), response))

    assert score.refusal_ok is False
    assert score.citation_ok is None
    assert score.grounded_ok is None
    assert score.got == "answered"
    assert score.passed is False
    assert score.failed == ["refusal"]


def test_refusing_a_question_that_should_be_answered_fails_every_check() -> None:
    score = score_outcome(outcome(question(), refusal()))

    assert score.refusal_ok is False
    assert score.citation_ok is False
    assert score.grounded_ok is False
    assert score.overlap is None
    assert score.failed == ["refusal", "citation", "groundedness"]


def test_the_expected_source_among_the_citations_is_a_citation_match() -> None:
    response = AskResponse(
        answer="A fixture is a function that provides test data.",
        sources=[
            Citation(source="uv-projects.md", chunk_index=0, distance=0.4, content="uv init"),
            Citation(source=SOURCE, chunk_index=3, distance=0.3, content=CHUNK),
        ],
        grounded=True,
    )

    score = score_outcome(outcome(question(), response))

    assert score.citation_ok is True
    assert score.cited == ["uv-projects.md", SOURCE]
    assert score.passed is True


def test_citations_that_miss_the_expected_source_are_a_citation_failure() -> None:
    response = answered("A fixture is a function that provides test data.", CHUNK, source="uv-projects.md")

    score = score_outcome(outcome(question(), response))

    assert score.refusal_ok is True
    assert score.citation_ok is False
    assert score.grounded_ok is True
    assert score.failed == ["citation"]


def test_an_answer_built_from_its_chunks_is_grounded() -> None:
    response = answered("A fixture is a function that provides test data.", CHUNK)

    score = score_outcome(outcome(question(), response))

    assert score.overlap is not None
    assert score.overlap >= GROUNDEDNESS_THRESHOLD
    assert score.grounded_ok is True


def test_an_answer_with_words_the_chunks_lack_is_not_grounded() -> None:
    response = answered("Paris hosts the Eiffel tower near the Seine river banks.", CHUNK)

    score = score_outcome(outcome(question(), response))

    assert score.overlap is not None
    assert score.overlap < GROUNDEDNESS_THRESHOLD
    assert score.grounded_ok is False
    assert score.failed == ["groundedness"]


def test_overlap_exactly_at_the_threshold_is_grounded() -> None:
    response = answered("alpha beta gamma delta", "alpha beta")

    score = score_outcome(outcome(question(), response))

    assert score.overlap == GROUNDEDNESS_THRESHOLD
    assert score.grounded_ok is True


def test_a_question_with_no_response_fails_every_applicable_check() -> None:
    score = score_outcome(outcome(question(), None, error="The language model is rate limited."))

    assert score.got == "error"
    assert score.error == "The language model is rate limited."
    assert score.passed is False
    assert score.failed == ["refusal", "citation", "groundedness"]


def test_an_error_on_a_question_that_should_be_refused_is_not_a_correct_refusal() -> None:
    score = score_outcome(outcome(question("Capital of France?", "refuse", None), None, error="boom"))

    assert score.refusal_ok is False
    assert score.failed == ["refusal"]


# --- totals --------------------------------------------------------------------


def test_totals_count_each_check_over_the_questions_it_applies_to() -> None:
    scores = [
        # right on every check
        score_outcome(outcome(question("a?"), answered("A fixture is a function.", CHUNK))),
        # wrong source, otherwise fine
        score_outcome(outcome(question("b?"), answered("A fixture is a function.", CHUNK, source="x.md"))),
        # refused when it should have answered
        score_outcome(outcome(question("c?"), refusal())),
        # refused as expected
        score_outcome(outcome(question("d?", "refuse", None), refusal())),
        # answered when it should have refused
        score_outcome(outcome(question("e?", "refuse", None), answered("Paris.", CHUNK))),
    ]

    totals = summarize(scores)

    assert totals.questions == 5
    assert totals.answerable == 3
    assert totals.refusal_passed == 3
    assert totals.citation_passed == 1
    assert totals.grounded_passed == 2
    assert totals.passed == 2
    assert totals.errors == 0


def test_totals_of_nothing_do_not_divide_by_zero() -> None:
    totals = summarize([])

    assert totals.questions == 0
    assert totals.mean_latency == 0.0
    assert totals.max_latency == 0.0


def test_totals_report_mean_and_max_latency_and_errors() -> None:
    scores = [
        score_outcome(outcome(question("a?"), refusal(), latency=1.0)),
        score_outcome(outcome(question("b?"), None, error="boom", latency=5.0)),
    ]

    totals = summarize(scores)

    assert totals.mean_latency == 3.0
    assert totals.max_latency == 5.0
    assert totals.errors == 1


def test_the_distance_threshold_the_eval_exercises_is_the_one_ask_uses() -> None:
    assert MAX_DISTANCE == 0.6


# --- running the questions -----------------------------------------------------


class Ticker:
    """A clock that moves 2 seconds each time it is read."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        self.now += 2.0
        return self.now


class Pauses:
    def __init__(self) -> None:
        self.waits: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.waits.append(seconds)


def test_every_question_is_asked_as_its_own_user_and_recorded_in_order() -> None:
    asked: list[tuple[str, str]] = []

    def ask(text: str, user: str) -> AskResponse:
        asked.append((text, user))
        return refusal() if text == "b?" else answered("An answer.", CHUNK)

    questions = [question("a?", user="alice"), question("b?", "refuse", None, user="bob")]

    outcomes = run_golden(questions, ask, pause_seconds=0, sleep=Pauses(), clock=Ticker())

    assert asked == [("a?", "alice"), ("b?", "bob")]
    assert [item.question for item in outcomes] == questions
    assert outcomes[0].response is not None and outcomes[0].response.grounded is True
    assert outcomes[1].response == refusal()
    assert all(item.error is None for item in outcomes)


def test_latency_is_measured_around_the_ask_call() -> None:
    outcomes = run_golden(
        [question("a?")],
        lambda text, user: refusal(),
        pause_seconds=0,
        sleep=Pauses(),
        clock=Ticker(),
    )

    assert outcomes[0].latency_seconds == 2.0


def test_the_runner_pauses_between_questions_but_not_before_the_first_or_after_the_last() -> None:
    pauses = Pauses()

    run_golden(
        [question("a?"), question("b?"), question("c?")],
        lambda text, user: refusal(),
        pause_seconds=4.0,
        sleep=pauses,
        clock=Ticker(),
    )

    assert pauses.waits == [4.0, 4.0]


def test_a_rate_limited_question_is_retried_after_a_wait() -> None:
    pauses = Pauses()
    calls = 0

    def ask(text: str, user: str) -> AskResponse:
        nonlocal calls
        calls += 1
        if calls < 3:
            raise ProviderError("The language model is rate limited right now. Try again soon.")
        return answered("An answer.", CHUNK)

    outcomes = run_golden(
        [question("a?")],
        ask,
        pause_seconds=0,
        attempts=3,
        retry_wait_seconds=30.0,
        sleep=pauses,
        clock=Ticker(),
    )

    assert calls == 3
    assert pauses.waits == [30.0, 30.0]
    assert outcomes[0].error is None
    assert outcomes[0].response is not None


def test_a_question_that_keeps_failing_is_recorded_with_its_error_and_the_run_goes_on() -> None:
    calls: list[str] = []

    def ask(text: str, user: str) -> AskResponse:
        calls.append(text)
        if text == "a?":
            raise ProviderTimeout("The language model took too long to answer.")
        return refusal()

    outcomes = run_golden(
        [question("a?"), question("b?", "refuse", None)],
        ask,
        pause_seconds=0,
        attempts=2,
        retry_wait_seconds=1.0,
        sleep=Pauses(),
        clock=Ticker(),
    )

    assert calls == ["a?", "a?", "b?"]
    assert outcomes[0].response is None
    assert outcomes[0].error == "The language model took too long to answer."
    assert outcomes[1].response == refusal()


def test_a_missing_api_key_stops_the_run_instead_of_failing_every_question() -> None:
    def ask(text: str, user: str) -> AskResponse:
        raise ProviderNotConfigured("The language model is not configured.")

    with pytest.raises(ProviderNotConfigured):
        run_golden([question("a?")], ask, pause_seconds=0, sleep=Pauses(), clock=Ticker())


def test_a_failure_that_is_not_the_models_stops_the_run() -> None:
    def ask(text: str, user: str) -> AskResponse:
        raise RuntimeError("database went away")

    with pytest.raises(RuntimeError, match="database went away"):
        run_golden([question("a?")], ask, pause_seconds=0, sleep=Pauses(), clock=Ticker())


def test_progress_gets_one_line_per_finished_question() -> None:
    lines: list[str] = []

    run_golden(
        [question("What is a fixture?"), question("Capital of France?", "refuse", None)],
        lambda text, user: refusal(),
        pause_seconds=0,
        sleep=Pauses(),
        clock=Ticker(),
        progress=lines.append,
    )

    assert len(lines) == 2
    assert lines[0].startswith("1/2")
    assert "What is a fixture?" in lines[0]
    assert lines[1].startswith("2/2")
