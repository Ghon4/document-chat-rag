import json
from pathlib import Path
from typing import Any

import pytest

from python_ai.ask import MAX_DISTANCE, refusal
from python_ai.evals import (
    ANSWER_KINDS,
    GROUNDEDNESS_THRESHOLD,
    KINDS,
    MIN_PER_KIND,
    MIN_QUESTIONS,
    GoldenQuestion,
    GoldenSetError,
    Outcome,
    load_golden_set,
    overlap,
    run_golden,
    score_outcome,
    summarize,
    summarize_by_kind,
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
    kind: str | None = None,
) -> GoldenQuestion:
    """A golden question. Without a kind, an answerable one is direct, a refused one off-topic."""
    chosen = kind or ("direct" if expect == "answer" else "off-topic")
    return GoldenQuestion(question=text, user=user, kind=chosen, expect=expect, source=source)  # type: ignore[arg-type]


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


DEFAULT_COUNTS = {"direct": 20, "multi-part": 12, "near-miss": 12, "off-topic": 9}


def entries(counts: dict[str, int] | None = None) -> list[dict[str, Any]]:
    """Golden entries as they appear in the file, a few more than the minimums by default."""
    items: list[dict[str, Any]] = []
    for kind, count in (counts or DEFAULT_COUNTS).items():
        for n in range(count):
            item: dict[str, Any] = {
                "question": f"A {kind} question number {n}?",
                "user": "public",
                "kind": kind,
                "expect": "answer" if kind in ANSWER_KINDS else "refuse",
            }
            if kind in ANSWER_KINDS:
                item["source"] = SOURCE
            items.append(item)
    return items


def write_golden(tmp_path: Path, data: Any) -> Path:
    path = tmp_path / "golden.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_minimums_and_the_kinds_are_named_constants() -> None:
    assert MIN_QUESTIONS == 50
    assert MIN_PER_KIND == 5
    assert KINDS == ("direct", "multi-part", "near-miss", "off-topic")
    assert ANSWER_KINDS == {"direct", "multi-part"}


def test_the_default_test_entries_meet_the_minimums() -> None:
    assert len(entries()) >= MIN_QUESTIONS
    assert all(count >= MIN_PER_KIND for count in DEFAULT_COUNTS.values())


def test_a_valid_file_loads_in_file_order_with_its_kinds(tmp_path: Path) -> None:
    path = write_golden(tmp_path, {"questions": entries()})

    loaded = load_golden_set(path)

    assert len(loaded) == 53
    assert loaded[0].question == "A direct question number 0?"
    assert loaded[0].kind == "direct"
    assert loaded[0].expect == "answer"
    assert loaded[0].source == SOURCE
    assert loaded[-1].kind == "off-topic"
    assert loaded[-1].expect == "refuse"
    assert loaded[-1].source is None
    assert [item.kind for item in loaded if item.kind == "multi-part"] == ["multi-part"] * 12


@pytest.mark.parametrize(
    "data",
    [
        entries(),
        {"items": entries()},
        {"questions": "none"},
        {"questions": entries(), "extra": 1},
        {"questions": [{"question": "No other fields?"}] + entries()[1:]},
        {"questions": [dict(entries()[0], surprise=True)] + entries()[1:]},
        {"questions": [{k: v for k, v in entries()[0].items() if k != "kind"}] + entries()[1:]},
        {"questions": [dict(entries()[0], kind="tricky")] + entries()[1:]},
    ],
    ids=[
        "a bare list",
        "wrong key",
        "questions not a list",
        "extra top-level key",
        "missing fields",
        "unknown field",
        "missing kind",
        "unknown kind",
    ],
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


def test_a_set_below_the_minimum_size_is_rejected(tmp_path: Path) -> None:
    counts = {"direct": 15, "multi-part": 12, "near-miss": 12, "off-topic": 10}
    assert sum(counts.values()) == MIN_QUESTIONS - 1
    path = write_golden(tmp_path, {"questions": entries(counts)})

    with pytest.raises(GoldenSetError, match="at least 50 questions, found 49"):
        load_golden_set(path)


def test_a_set_of_exactly_the_minimum_size_is_accepted(tmp_path: Path) -> None:
    counts = {"direct": 20, "multi-part": 10, "near-miss": 10, "off-topic": 10}

    assert len(load_golden_set(write_golden(tmp_path, {"questions": entries(counts)}))) == MIN_QUESTIONS


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_needs_a_few_questions(tmp_path: Path, kind: str) -> None:
    counts = dict(DEFAULT_COUNTS)
    counts[kind] = MIN_PER_KIND - 1
    counts["direct" if kind != "direct" else "off-topic"] += 30
    path = write_golden(tmp_path, {"questions": entries(counts)})

    with pytest.raises(GoldenSetError, match=f"at least {MIN_PER_KIND} {kind} questions, found {MIN_PER_KIND - 1}"):
        load_golden_set(path)


@pytest.mark.parametrize(
    ("kind", "expect"),
    [("direct", "refuse"), ("multi-part", "refuse"), ("near-miss", "answer"), ("off-topic", "answer")],
)
def test_the_kind_must_agree_with_the_expectation(tmp_path: Path, kind: str, expect: str) -> None:
    data = entries()
    data[0]["kind"] = kind
    data[0]["expect"] = expect
    if expect == "refuse":
        del data[0]["source"]

    with pytest.raises(GoldenSetError, match="kind"):
        load_golden_set(write_golden(tmp_path, {"questions": data}))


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
    assert len(load_golden_set(path, known_sources={SOURCE})) == 53


def test_the_committed_golden_set_is_valid_and_cites_real_corpus_files() -> None:
    known = {file.name for file in read_corpus(ROOT / "corpus")}

    loaded = load_golden_set(ROOT / "evals" / "golden.json", known_sources=known)

    assert len(loaded) >= MIN_QUESTIONS
    assert {item.source for item in loaded if item.source} <= known


def test_the_committed_golden_set_has_every_kind_and_keeps_the_original_questions() -> None:
    loaded = load_golden_set(ROOT / "evals" / "golden.json")
    by_kind = {kind: [item for item in loaded if item.kind == kind] for kind in KINDS}

    assert all(len(items) >= MIN_PER_KIND for items in by_kind.values())
    assert all(item.expect == "refuse" for item in by_kind["near-miss"] + by_kind["off-topic"])
    assert all(item.source is not None for item in by_kind["direct"] + by_kind["multi-part"])
    # The Dec 2 run covered these, so a later run can be compared question by question.
    texts = [item.question for item in loaded]
    assert texts[0] == "How do I start a FastAPI app in development mode?"
    assert (
        "In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields?"
        in texts
    )
    assert len(texts) - len(set(texts)) == 0


# What the near-miss questions ask about. The corpus has none of these, which is
# what makes refusing them correct even though the words around them match.
NOT_IN_THE_CORPUS = (
    "oauth2",
    "dependency injection",
    "background task",
    "file upload",
    "basesettings",
    "field serializer",
    "discriminated union",
    "monkeypatch",
    "pytest-cov",
    "xdist",
    "uv venv",
    "python pin",
)


def test_the_topics_the_near_misses_rely_on_are_absent_from_the_corpus() -> None:
    corpus = " ".join(file.text.lower() for file in read_corpus(ROOT / "corpus"))

    assert [term for term in NOT_IN_THE_CORPUS if term in corpus] == []


def test_every_near_miss_is_about_a_covered_tool_but_asks_for_something_the_corpus_lacks() -> None:
    near_misses = [item for item in load_golden_set(ROOT / "evals" / "golden.json") if item.kind == "near-miss"]

    for item in near_misses:
        text = item.question.lower()
        assert any(tool in text for tool in ("fastapi", "pydantic", "pytest", "uv")), item.question
        assert any(term in text for term in NOT_IN_THE_CORPUS), item.question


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


# --- kinds ---------------------------------------------------------------------


def test_a_score_carries_the_kind_of_its_question() -> None:
    score = score_outcome(outcome(question("a?", kind="multi-part"), refusal()))

    assert score.kind == "multi-part"


def test_a_near_miss_that_is_refused_passes() -> None:
    asked = question("How do I use Depends in FastAPI?", "refuse", None, kind="near-miss")

    score = score_outcome(outcome(asked, refusal()))

    assert score.passed is True
    assert score.citation_ok is None
    assert score.grounded_ok is None


def test_a_near_miss_that_is_answered_from_look_alike_chunks_fails_the_refusal_check() -> None:
    asked = question("How do I use Depends in FastAPI?", "refuse", None, kind="near-miss")
    response = answered("Declare a parameter of the model type.", CHUNK, source="fastapi-request-body.md")

    score = score_outcome(outcome(asked, response))

    assert score.refusal_ok is False
    assert score.failed == ["refusal"]
    assert score.cited == ["fastapi-request-body.md"]


def test_a_multi_part_question_is_scored_like_any_answerable_question() -> None:
    asked = question("a and b?", kind="multi-part")

    assert score_outcome(outcome(asked, answered("A fixture is a function.", CHUNK))).passed is True
    refused = score_outcome(outcome(asked, refusal()))
    assert refused.failed == ["refusal", "citation", "groundedness"]


def test_totals_are_split_by_kind_in_the_fixed_order_and_only_for_kinds_that_ran() -> None:
    scores = [
        score_outcome(outcome(question("a?", kind="multi-part"), refusal())),
        score_outcome(outcome(question("b?"), answered("A fixture is a function.", CHUNK))),
        score_outcome(outcome(question("c?", kind="multi-part"), answered("A fixture is a function.", CHUNK))),
        score_outcome(outcome(question("d?", "refuse", None, kind="near-miss"), answered("Paris.", CHUNK))),
    ]

    by_kind = summarize_by_kind(scores)

    assert list(by_kind) == ["direct", "multi-part", "near-miss"]
    assert (by_kind["direct"].questions, by_kind["direct"].passed) == (1, 1)
    assert (by_kind["multi-part"].questions, by_kind["multi-part"].passed) == (2, 1)
    assert (by_kind["near-miss"].questions, by_kind["near-miss"].passed) == (1, 0)
    assert by_kind["multi-part"].refusal_passed == 1
    assert by_kind["multi-part"].answerable == 2
    assert by_kind["near-miss"].answerable == 0


def test_the_kind_totals_add_up_to_the_overall_totals() -> None:
    scores = [
        score_outcome(outcome(question("a?", kind="multi-part"), refusal())),
        score_outcome(outcome(question("b?"), answered("A fixture is a function.", CHUNK))),
        score_outcome(outcome(question("c?", "refuse", None, kind="near-miss"), refusal())),
        score_outcome(outcome(question("d?", "refuse", None), None, error="boom")),
    ]

    by_kind = summarize_by_kind(scores)
    overall = summarize(scores)

    assert sum(item.questions for item in by_kind.values()) == overall.questions
    assert sum(item.passed for item in by_kind.values()) == overall.passed
    assert sum(item.errors for item in by_kind.values()) == overall.errors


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


def test_the_ci_workflow_does_not_run_the_eval() -> None:
    # The eval calls the Gemini API and needs a key, so it stays a local command.
    workflow = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")

    assert "python_ai.cli" not in workflow
    assert "LLM_API_KEY" not in workflow
