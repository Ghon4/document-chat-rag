from datetime import date

from python_ai.ask import MAX_DISTANCE, refusal
from python_ai.evals import (
    GROUNDEDNESS_THRESHOLD,
    WORST_FAILURES_SHOWN,
    EvalResults,
    GoldenQuestion,
    Kind,
    Outcome,
    Score,
    build_results,
    render_report,
    score_outcome,
    summarize,
    summary_lines,
)
from python_ai.schemas import AskResponse, Citation

TODAY = date(2026, 12, 2)
MODEL = "test-model"

GOOD_ANSWER = "A fixture is a function that provides test data."
CHUNK = "A fixture is a function that provides test data to a test."


def ask_for(text: str, source: str = "pytest-fixtures.md", kind: Kind = "direct") -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", kind=kind, expect="answer", source=source)


def refuse_for(text: str, kind: Kind = "off-topic") -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", kind=kind, expect="refuse", source=None)


def answered(answer: str, source: str = "pytest-fixtures.md", chunk: str = CHUNK) -> AskResponse:
    return AskResponse(
        answer=answer,
        sources=[Citation(source=source, chunk_index=0, distance=0.3, content=chunk)],
        grounded=True,
    )


def scored(asked: GoldenQuestion, response: AskResponse | None, *, error: str | None = None, latency: float = 1.5) -> Score:
    return score_outcome(Outcome(question=asked, response=response, error=error, latency_seconds=latency))


def results_for(scores: list[Score], on: date = TODAY, model: str = MODEL) -> EvalResults:
    return build_results(scores, generated_on=on, model=model)


def report_for(scores: list[Score], previous: EvalResults | None = None) -> str:
    return render_report(results_for(scores), previous)


def mixed_run() -> list[Score]:
    return [
        scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
        scored(ask_for("How do I parametrize a test?"), answered(GOOD_ANSWER, source="uv-projects.md")),
        scored(ask_for("What is autouse?"), refusal()),
        scored(refuse_for("Capital of France?"), refusal()),
        scored(refuse_for("Who wrote Hamlet?"), answered("Shakespeare.")),
    ]


def test_the_report_starts_with_the_title_run_details_and_the_thresholds() -> None:
    lines = report_for(mixed_run()).splitlines()

    assert lines[0] == "# Eval report"
    text = "\n".join(lines)
    assert "2026-12-02" in text
    assert MODEL in text
    assert f"{GROUNDEDNESS_THRESHOLD:.2f}" in text
    assert str(MAX_DISTANCE) in text
    assert "5 questions (3 answerable, 2 to refuse)" in text


def test_the_totals_table_shows_passed_over_applicable_for_each_check() -> None:
    report = report_for(mixed_run())

    assert "| Refusal correct | 3 | 5 | 60% |" in report
    assert "| Citation correct | 1 | 3 | 33% |" in report
    assert "| Grounded (overlap >= 0.50) | 2 | 3 | 67% |" in report
    assert "Questions with every check passed: 2 of 5" in report
    assert "Latency: mean 1.5 s, max 1.5 s" in report
    assert "Errors (no response): 0" in report


def test_the_per_question_table_has_one_row_per_question_in_order() -> None:
    report = report_for(mixed_run())
    section = report.split("## Per question")[1].split("## Worst failures")[0]
    rows = [line for line in section.splitlines() if line.startswith("| ") and not line.startswith("| # ") and "---" not in line]

    assert len(rows) == 5
    assert rows[0].startswith("| 1 | How do fixtures work? | answer | answered | pass | pass | pass | 1.00 | 1.5 s |")
    assert rows[1].startswith("| 2 | How do I parametrize a test? | answer | answered | pass | FAIL | pass |")
    assert rows[2].startswith("| 3 | What is autouse? | answer | refused | FAIL | FAIL | FAIL | - |")
    assert rows[3].startswith("| 4 | Capital of France? | refuse | refused | pass | - | - | - |")
    assert rows[4].startswith("| 5 | Who wrote Hamlet? | refuse | answered | FAIL | - | - | - |")


def test_a_question_with_an_error_shows_as_an_error_row() -> None:
    report = report_for([scored(ask_for("How do fixtures work?"), None, error="rate limited")])

    assert "| 1 | How do fixtures work? | answer | error | FAIL | FAIL | FAIL | - |" in report
    assert "Errors (no response): 1" in report


def test_a_pipe_or_newline_in_a_question_does_not_break_the_table() -> None:
    report = report_for([scored(refuse_for("a | b\nc?"), refusal())])

    assert "| 1 | a \\| b c? | refuse |" in report


def test_the_worst_failures_are_shown_in_full() -> None:
    long_answer = "Paris hosts the Eiffel tower. " * 40
    scores = [scored(ask_for("How do fixtures work?"), answered(long_answer.strip()))]

    section = report_for(scores).split("## Worst failures")[1]

    assert "### 1. How do fixtures work?" in section
    assert "Expected: answer, citing pytest-fixtures.md" in section
    assert "Got: answered" in section
    assert "Cited: pytest-fixtures.md" in section
    assert "Failed checks: groundedness" in section
    assert "Overlap: 0.00" in section
    assert long_answer.strip() in section


def test_a_refusal_failure_shows_the_answer_that_should_not_have_been_given() -> None:
    scores = [scored(refuse_for("Who wrote Hamlet?"), answered("Shakespeare wrote Hamlet."))]

    section = report_for(scores).split("## Worst failures")[1]

    assert "Expected: refuse" in section
    assert "Shakespeare wrote Hamlet." in section


def test_an_error_failure_shows_the_error_message() -> None:
    scores = [scored(ask_for("How do fixtures work?"), None, error="The language model is rate limited.")]

    section = report_for(scores).split("## Worst failures")[1]

    assert "Got: error" in section
    assert "The language model is rate limited." in section


def test_the_failure_with_the_most_failed_checks_comes_first() -> None:
    scores = [
        scored(ask_for("citation miss only?"), answered(GOOD_ANSWER, source="uv-projects.md")),
        scored(ask_for("refused outright?"), refusal()),
    ]

    section = report_for(scores).split("## Worst failures")[1]

    assert section.index("refused outright?") < section.index("citation miss only?")


def test_only_the_worst_few_failures_are_listed() -> None:
    scores = [scored(ask_for(f"question {n}?"), refusal()) for n in range(WORST_FAILURES_SHOWN + 3)]

    section = report_for(scores).split("## Worst failures")[1]

    assert section.count("### ") == WORST_FAILURES_SHOWN
    assert f"{WORST_FAILURES_SHOWN + 3} of {WORST_FAILURES_SHOWN + 3} questions failed" in section


def test_a_run_with_no_failures_says_so() -> None:
    scores = [
        scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
        scored(refuse_for("Capital of France?"), refusal()),
    ]

    report = report_for(scores)

    assert "No failing questions." in report
    assert "### " not in report


def test_the_report_is_the_same_text_every_time_for_the_same_run() -> None:
    assert report_for(mixed_run()) == report_for(mixed_run())
    assert report_for(mixed_run()).endswith("\n")


def test_the_console_summary_has_one_line_per_total() -> None:
    lines = summary_lines(summarize(mixed_run()))

    assert lines == [
        "refusal correct: 3/5",
        "citation correct: 1/3",
        "grounded: 2/3",
        "every check passed: 2/5",
        "errors (no response): 0",
    ]


# --- by kind -------------------------------------------------------------------


def kinds_run() -> list[Score]:
    return [
        scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
        scored(ask_for("What is autouse?"), refusal()),
        scored(ask_for("Parametrize and share?", kind="multi-part"), answered(GOOD_ANSWER)),
        scored(refuse_for("How do I use Depends in FastAPI?", kind="near-miss"), refusal()),
        scored(refuse_for("How do I use OAuth2 in FastAPI?", kind="near-miss"), answered("Use OAuth2.")),
        scored(refuse_for("Capital of France?"), refusal()),
    ]


def test_the_report_has_a_table_of_results_per_kind() -> None:
    report = report_for(kinds_run())
    section = report.split("## By kind")[1].split("## ")[0]

    assert "| Kind | Questions | Every check passed | Rate |" in section
    assert "| direct | 2 | 1 | 50% |" in section
    assert "| multi-part | 1 | 1 | 100% |" in section
    assert "| near-miss | 2 | 1 | 50% |" in section
    assert "| off-topic | 1 | 1 | 100% |" in section


def test_kinds_are_listed_in_the_fixed_order() -> None:
    section = report_for(kinds_run()).split("## By kind")[1].split("## ")[0]

    assert section.index("| direct |") < section.index("| multi-part |")
    assert section.index("| multi-part |") < section.index("| near-miss |")
    assert section.index("| near-miss |") < section.index("| off-topic |")


def test_a_kind_that_did_not_run_has_no_row() -> None:
    section = report_for(mixed_run()).split("## By kind")[1].split("## ")[0]

    assert "| direct |" in section
    assert "| off-topic |" in section
    assert "near-miss" not in section
    assert "multi-part" not in section


def test_the_sections_keep_their_order_with_the_new_ones_between_totals_and_the_table() -> None:
    report = report_for(kinds_run())
    order = ["## Totals", "## By kind", "## Change since the previous results", "## Per question", "## Worst failures"]

    positions = [report.index(heading) for heading in order]

    assert positions == sorted(positions)


# --- change since the previous results -----------------------------------------


def test_without_previous_results_the_report_says_there_is_nothing_to_compare() -> None:
    section = report_for(mixed_run()).split("## Change since the previous results")[1].split("## ")[0]

    assert "No previous results to compare against." in section


def previous_for(scores: list[Score]) -> EvalResults:
    return results_for(scores, on=date(2026, 12, 1), model="older-model")


def test_the_delta_names_new_passes_new_failures_and_what_stayed_the_same() -> None:
    previous = previous_for(
        [
            scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),  # passed, passes again
            scored(ask_for("What is autouse?"), refusal()),  # failed, now passes
            scored(ask_for("What are scopes?"), answered(GOOD_ANSWER)),  # passed, now fails
            scored(refuse_for("Capital of France?"), answered("Paris.")),  # failed, still fails
        ],
    )
    current = [
        scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
        scored(ask_for("What is autouse?"), answered(GOOD_ANSWER)),
        scored(ask_for("What are scopes?"), refusal()),
        scored(refuse_for("Capital of France?"), answered("Paris.")),
    ]

    section = report_for(current, previous).split("## Change since the previous results")[1].split("## ")[0]

    assert "Compared with the run of 2026-12-01 (model older-model)." in section
    assert "New passes: 1\n- #2 What is autouse?" in section
    assert "New failures: 1\n- #3 What are scopes?" in section
    assert "Unchanged: 1 still passing, 1 still failing" in section
    assert "New questions" not in section
    assert "Removed questions" not in section


def test_questions_added_or_removed_since_the_previous_run_are_counted_separately() -> None:
    previous = previous_for(
        [
            scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
            scored(ask_for("A question that was dropped?"), answered(GOOD_ANSWER)),
        ],
    )
    current = [
        scored(ask_for("How do fixtures work?"), answered(GOOD_ANSWER)),
        scored(ask_for("A new passing question?"), answered(GOOD_ANSWER)),
        scored(ask_for("A new failing question?"), refusal()),
    ]

    section = report_for(current, previous).split("## Change since the previous results")[1].split("## ")[0]

    assert "New questions: 2 (1 passing)" in section
    assert "Removed questions: 1\n- A question that was dropped?" in section
    assert "New failures: 0" in section


def test_a_run_identical_to_the_previous_one_shows_no_change() -> None:
    scores = kinds_run()

    section = report_for(scores, results_for(scores)).split("## Change since the previous results")[1].split("## ")[0]

    assert "New passes: 0" in section
    assert "New failures: 0" in section
    assert "Unchanged: 4 still passing, 2 still failing" in section


def test_the_report_with_a_delta_is_the_same_text_every_time() -> None:
    previous = previous_for(mixed_run())

    assert report_for(kinds_run(), previous) == report_for(kinds_run(), previous)


def test_the_report_is_generated_from_the_results_not_from_the_scores() -> None:
    results = results_for(kinds_run())
    reloaded = EvalResults.model_validate_json(results.model_dump_json())

    assert render_report(reloaded, None) == render_report(results, None)
