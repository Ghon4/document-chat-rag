import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from python_ai.ask import MAX_DISTANCE, refusal
from python_ai.evals import (
    GROUNDEDNESS_THRESHOLD,
    RESULTS_VERSION,
    EvalResults,
    GoldenQuestion,
    Kind,
    Outcome,
    ResultsError,
    Score,
    build_results,
    compute_delta,
    delta_lines,
    kind_lines,
    load_results,
    results_text,
    score_outcome,
    summarize,
    write_results,
)
from python_ai.schemas import AskResponse, Citation

ROOT = Path(__file__).parent.parent

SOURCE = "pytest-fixtures.md"
CHUNK = "A fixture is a function that provides test data to a test."
GOOD = "A fixture is a function that provides test data."
DAY = date(2026, 12, 3)


def ask_for(text: str, kind: Kind = "direct") -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", kind=kind, expect="answer", source=SOURCE)


def refuse_for(text: str, kind: Kind = "off-topic") -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", kind=kind, expect="refuse", source=None)


def answered(answer: str = GOOD) -> AskResponse:
    return AskResponse(
        answer=answer,
        sources=[Citation(source=SOURCE, chunk_index=1, distance=0.3, content=CHUNK)],
        grounded=True,
    )


def scored(asked: GoldenQuestion, response: AskResponse | None, *, error: str | None = None) -> Score:
    return score_outcome(Outcome(question=asked, response=response, error=error, latency_seconds=1.234))


def sample_scores() -> list[Score]:
    return [
        scored(ask_for("How do fixtures work?"), answered()),
        scored(ask_for("Parametrize and share?", "multi-part"), refusal()),
        scored(refuse_for("How do I use Depends in FastAPI?", "near-miss"), refusal()),
        scored(refuse_for("Capital of France?"), None, error="rate limited"),
    ]


def sample_results() -> EvalResults:
    return build_results(sample_scores(), generated_on=DAY, model="test-model")


# --- building the results ------------------------------------------------------


def test_the_results_carry_the_run_settings() -> None:
    results = sample_results()

    assert results.version == RESULTS_VERSION == 1
    assert results.generated_on == DAY
    assert results.model == "test-model"
    assert results.groundedness_threshold == GROUNDEDNESS_THRESHOLD
    assert results.max_distance == MAX_DISTANCE


def test_each_question_keeps_what_the_report_needs() -> None:
    first, second, third, fourth = sample_results().questions

    assert first.question == "How do fixtures work?"
    assert (first.user, first.kind, first.expect, first.source) == ("public", "direct", "answer", SOURCE)
    assert (first.got, first.answer, first.cited, first.error) == ("answered", GOOD, [SOURCE], None)
    assert (first.refusal_ok, first.citation_ok, first.grounded_ok) == (True, True, True)
    assert first.overlap == 1.0
    assert first.passed is True
    assert first.failed == []

    assert (second.kind, second.got, second.cited) == ("multi-part", "refused", [])
    assert second.passed is False
    assert second.failed == ["refusal", "citation", "groundedness"]
    assert second.overlap is None

    assert (third.kind, third.expect, third.source, third.passed) == ("near-miss", "refuse", None, True)
    assert (third.citation_ok, third.grounded_ok) == (None, None)

    assert (fourth.got, fourth.error, fourth.answer, fourth.passed) == ("error", "rate limited", None, False)


def test_questions_stay_in_run_order() -> None:
    assert [item.question for item in sample_results().questions] == [score.question.question for score in sample_scores()]


def test_latency_and_overlap_are_rounded_so_the_file_stays_readable() -> None:
    score = scored(ask_for("a?"), answered("A fixture is a function that provides test data and more words."))

    item = build_results([score], generated_on=DAY, model="m").questions[0]

    assert item.latency_seconds == 1.23
    assert item.overlap is not None
    assert item.overlap == round(item.overlap, 4)


def test_the_totals_match_the_console_summary_numbers() -> None:
    results = sample_results()
    totals = summarize(sample_scores())

    assert results.totals.questions == totals.questions == 4
    assert results.totals.passed == totals.passed == 2
    assert results.totals.errors == totals.errors == 1
    assert results.totals.refusal_passed == totals.refusal_passed
    assert results.totals.citation_passed == totals.citation_passed
    assert results.totals.grounded_passed == totals.grounded_passed


def test_the_results_hold_totals_per_kind_in_the_fixed_order() -> None:
    results = sample_results()

    assert list(results.by_kind) == ["direct", "multi-part", "near-miss", "off-topic"]
    assert [(name, item.questions, item.passed) for name, item in results.by_kind.items()] == [
        ("direct", 1, 1),
        ("multi-part", 1, 0),
        ("near-miss", 1, 1),
        ("off-topic", 1, 0),
    ]


def test_the_console_has_one_line_per_kind() -> None:
    assert kind_lines(sample_results().by_kind) == [
        "direct: 1/1",
        "multi-part: 0/1",
        "near-miss: 1/1",
        "off-topic: 0/1",
    ]


# --- the file ------------------------------------------------------------------


def test_the_results_text_is_json_ending_in_a_newline_with_the_expected_keys() -> None:
    text = results_text(sample_results())
    data = json.loads(text)

    assert text.endswith("}\n")
    assert list(data) == [
        "version",
        "generated_on",
        "model",
        "groundedness_threshold",
        "max_distance",
        "totals",
        "by_kind",
        "questions",
    ]
    assert data["generated_on"] == "2026-12-03"
    assert data["questions"][0]["passed"] is True
    assert data["questions"][1]["failed"] == ["refusal", "citation", "groundedness"]
    assert data["by_kind"]["near-miss"]["questions"] == 1


def test_the_same_run_gives_the_same_text() -> None:
    assert results_text(sample_results()) == results_text(sample_results())


def test_results_survive_a_write_and_a_read(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "results.json"

    write_results(path, sample_results())

    assert load_results(path) == sample_results()


def test_writing_replaces_the_file_as_a_whole(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    path.write_text("x" * 100_000, encoding="utf-8")

    write_results(path, sample_results())

    assert path.read_text(encoding="utf-8") == results_text(sample_results())


def test_a_missing_results_file_is_reported_by_name(tmp_path: Path) -> None:
    with pytest.raises(ResultsError, match="nope.json"):
        load_results(tmp_path / "nope.json")


def test_a_results_file_that_is_not_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    path.write_text("{ not json", encoding="utf-8")

    with pytest.raises(ResultsError, match="not valid JSON"):
        load_results(path)


def raw_results() -> dict[str, Any]:
    return json.loads(results_text(sample_results()))


@pytest.mark.parametrize(
    "change",
    [
        lambda data: data.pop("questions"),
        lambda data: data.update(version=2),
        lambda data: data.update(extra=1),
        lambda data: data.update(generated_on="yesterday"),
        lambda data: data["questions"][0].update(kind="tricky"),
        lambda data: data["questions"][0].update(got="maybe"),
        lambda data: data["questions"][0].pop("passed"),
        lambda data: data["questions"][0].update(surprise=True),
        lambda data: data["questions"].append(dict(data["questions"][0])),
        lambda data: data["questions"][0].update(passed=False),
        lambda data: data["questions"][1].update(passed=True),
    ],
    ids=[
        "no questions",
        "other version",
        "extra key",
        "bad date",
        "unknown kind",
        "unknown outcome",
        "missing passed",
        "unknown question field",
        "same question twice",
        "passed contradicts failed",
        "failed contradicts passed",
    ],
)
def test_a_results_file_with_the_wrong_content_is_rejected(tmp_path: Path, change: Any) -> None:
    data = raw_results()
    change(data)
    path = tmp_path / "results.json"
    path.write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ResultsError, match="results.json"):
        load_results(path)


def test_a_results_file_that_is_not_an_object_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "results.json"
    path.write_text("[1, 2]", encoding="utf-8")

    with pytest.raises(ResultsError):
        load_results(path)


def test_the_committed_results_file_is_valid_once_it_exists() -> None:
    path = ROOT / "evals" / "results.json"
    if not path.exists():
        pytest.skip("no committed results yet: run the eval once and commit evals/results.json")

    results = load_results(path)

    assert results.totals.questions == len(results.questions)
    assert results.totals.passed == sum(1 for item in results.questions if item.passed)


# --- the delta -----------------------------------------------------------------


def run_of(**verdicts: bool | None) -> EvalResults:
    """Results where each named question passed (True) or failed (False). None leaves it out."""
    scores: list[Score] = []
    for name, ok in verdicts.items():
        if ok is None:
            continue
        asked = ask_for(name.replace("_", " ") + "?")
        scores.append(scored(asked, answered() if ok else refusal()))
    return build_results(scores, generated_on=DAY, model="m")


def test_the_delta_sorts_every_question_into_one_bucket() -> None:
    previous = run_of(stays_up=True, stays_down=False, now_up=False, now_down=True, dropped=True, gone_bad=None)
    current = run_of(stays_up=True, stays_down=False, now_up=True, now_down=False, brand_new=True, new_bad=False)

    delta = compute_delta(previous, current)

    assert delta.new_passes == ["now up?"]
    assert delta.new_failures == ["now down?"]
    assert delta.still_passing == 1
    assert delta.still_failing == 1
    assert delta.added == ["brand new?", "new bad?"]
    assert delta.added_passing == 1
    assert delta.removed == ["dropped?"]


def test_the_regressions_are_exactly_the_new_failures() -> None:
    previous = run_of(a=True, b=True, c=False)
    current = run_of(a=False, b=True, c=False)

    assert compute_delta(previous, current).regressions == ["a?"]


def test_a_failing_new_question_and_a_removed_question_are_not_regressions() -> None:
    previous = run_of(a=True, gone=True)
    current = run_of(a=True, new_hard=False)

    assert compute_delta(previous, current).regressions == []


def test_a_question_that_failed_before_and_fails_again_is_not_a_regression() -> None:
    assert compute_delta(run_of(a=False), run_of(a=False)).regressions == []


def test_a_question_that_now_errors_is_a_regression_if_it_passed_before() -> None:
    previous = run_of(a=True)
    current = build_results([scored(ask_for("a?"), None, error="timeout")], generated_on=DAY, model="m")

    assert compute_delta(previous, current).regressions == ["a?"]


def test_questions_are_matched_by_their_text_whatever_their_position() -> None:
    previous = run_of(first=True, second=False)
    current = run_of(second=True, first=False)

    delta = compute_delta(previous, current)

    assert delta.new_passes == ["second?"]
    assert delta.new_failures == ["first?"]


def test_the_delta_remembers_which_run_it_compares_against() -> None:
    previous = build_results([], generated_on=date(2026, 12, 1), model="older")

    delta = compute_delta(previous, run_of(a=True))

    assert (delta.previous_date, delta.previous_model) == (date(2026, 12, 1), "older")


def test_the_console_lines_for_a_delta_list_the_regressions_by_name() -> None:
    delta = compute_delta(run_of(a=True, b=False, c=True), run_of(a=False, b=True, c=True, d=True))

    assert delta_lines(delta) == [
        "compared with the run of 2026-12-03 (model m)",
        "new passes: 1",
        "new failures: 1",
        "  - a?",
        "unchanged: 1 still passing, 0 still failing",
        "new questions: 1 (1 passing)",
    ]


def test_the_console_lines_for_a_clean_delta_have_no_failure_list() -> None:
    lines = delta_lines(compute_delta(run_of(a=True), run_of(a=True)))

    assert lines == [
        "compared with the run of 2026-12-03 (model m)",
        "new passes: 0",
        "new failures: 0",
        "unchanged: 1 still passing, 0 still failing",
    ]
