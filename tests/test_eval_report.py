from datetime import date

from python_ai.ask import MAX_DISTANCE, refusal
from python_ai.evals import (
    GROUNDEDNESS_THRESHOLD,
    WORST_FAILURES_SHOWN,
    GoldenQuestion,
    Outcome,
    Score,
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


def ask_for(text: str, source: str = "pytest-fixtures.md") -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", expect="answer", source=source)


def refuse_for(text: str) -> GoldenQuestion:
    return GoldenQuestion(question=text, user="public", expect="refuse", source=None)


def answered(answer: str, source: str = "pytest-fixtures.md", chunk: str = CHUNK) -> AskResponse:
    return AskResponse(
        answer=answer,
        sources=[Citation(source=source, chunk_index=0, distance=0.3, content=chunk)],
        grounded=True,
    )


def scored(asked: GoldenQuestion, response: AskResponse | None, *, error: str | None = None, latency: float = 1.5) -> Score:
    return score_outcome(Outcome(question=asked, response=response, error=error, latency_seconds=latency))


def report_for(scores: list[Score]) -> str:
    return render_report(scores, generated_on=TODAY, model=MODEL)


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
