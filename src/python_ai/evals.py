"""Scoring the ask path against a golden set of questions.

A run sends every golden question through the same code /ask uses and checks
three things without any model judging the result:

- refusal: the answer was refused exactly when the golden set says it should be;
- citation: for an answerable question, the expected source file is among the
  cited sources;
- groundedness: for an answerable question, enough of the answer's words appear
  in the chunks it cites (a rough proxy, see overlap).

The report turns the scores into a Markdown file that is committed, so a change
in quality shows up as a change in the diff.
"""

import json
import re
import time
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, ValidationError, field_validator, model_validator

from python_ai.ask import MAX_DISTANCE
from python_ai.llm import LLMError, ProviderNotConfigured
from python_ai.schemas import AskResponse

# The golden set is exactly this big, so a question cannot be dropped quietly.
EXPECTED_ANSWERABLE = 22
EXPECTED_REFUSALS = 9

# An answer is grounded when at least this share of its distinct words, filler
# words left out, also appear in the chunks it cites.
GROUNDEDNESS_THRESHOLD = 0.5

# How many failing questions the report prints in full.
WORST_FAILURES_SHOWN = 5

# The free tier limits requests per minute, so the runner pauses between
# questions, and tries a question again if the model call fails.
DEFAULT_PAUSE_SECONDS = 4.0
ATTEMPTS_PER_QUESTION = 3
RETRY_WAIT_SECONDS = 30.0

Ask = Callable[[str, str], AskResponse]  # (question, user) -> the ask path's response

# Words that say little about the content. Without this list nearly every
# answer would overlap with any chunk through "the", "is" and "a".
STOPWORDS = frozenset(
    "a an and are as at be been by can do does for from has have how i if in is it its "
    "not of on or so that the then this to was were what when which who will with you your".split()
)

_WORD = re.compile(r"[a-z0-9_]+")


# --- the golden set ------------------------------------------------------------


class GoldenSetError(ValueError):
    """The golden set file is missing or wrong. The message is safe to print."""


def _not_blank(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("must not be blank")
    return stripped


class GoldenQuestion(BaseModel):
    """One question, who asks it, and what a correct run does with it."""

    model_config = ConfigDict(extra="forbid")

    question: str
    user: str
    expect: Literal["answer", "refuse"]
    # The corpus file that has to be cited. Only for questions that are answered.
    source: str | None = None

    @field_validator("question", "user", "source")
    @classmethod
    def must_not_be_blank(cls, value: str | None) -> str | None:
        return None if value is None else _not_blank(value)

    @model_validator(mode="after")
    def source_goes_with_answer(self) -> Self:
        if self.expect == "answer" and self.source is None:
            raise ValueError("an answerable question needs a source")
        if self.expect == "refuse" and self.source is not None:
            raise ValueError("a question that must be refused cannot have a source")
        return self


class _GoldenFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    questions: list[GoldenQuestion]


def _describe(error: ValidationError) -> str:
    parts = []
    for item in error.errors()[:5]:
        where = ".".join(str(step) for step in item["loc"])
        message = item["msg"].removeprefix("Value error, ")
        parts.append(f"{where}: {message}" if where else message)
    return "; ".join(parts)


def load_golden_set(
    path: Path,
    known_sources: Collection[str] | None = None,
) -> list[GoldenQuestion]:
    """Read and check the golden set.

    The file is {"questions": [...]}. Besides the shape of each entry it must
    hold EXPECTED_ANSWERABLE answerable and EXPECTED_REFUSALS refused questions,
    with no question twice. If known_sources is given, every expected source has
    to be one of them, so a misspelled file name is caught before any model call.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise GoldenSetError(f"Golden set file not found: {path}") from None
    try:
        data = json.loads(text)
    except ValueError:
        raise GoldenSetError(f"{path.name} is not valid JSON.") from None
    try:
        questions = _GoldenFile.model_validate(data).questions
    except ValidationError as exc:
        raise GoldenSetError(f"{path.name} is not a valid golden set: {_describe(exc)}") from None

    seen: set[str] = set()
    for item in questions:
        if item.question in seen:
            raise GoldenSetError(f'The question "{item.question}" appears twice in {path.name}.')
        seen.add(item.question)

    answerable = sum(1 for item in questions if item.expect == "answer")
    refusals = len(questions) - answerable
    if (answerable, refusals) != (EXPECTED_ANSWERABLE, EXPECTED_REFUSALS):
        raise GoldenSetError(
            f"The golden set must have {EXPECTED_ANSWERABLE} answerable and "
            f"{EXPECTED_REFUSALS} refused questions, found {answerable} and {refusals}.",
        )

    if known_sources is not None:
        for item in questions:
            if item.source is not None and item.source not in known_sources:
                raise GoldenSetError(
                    f'The source "{item.source}" of "{item.question}" is not a corpus file.',
                )
    return questions


# --- groundedness proxy --------------------------------------------------------


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.lower()))


def overlap(answer: str, chunks: Sequence[str]) -> float:
    """The share of the answer's distinct content words found in the chunks.

    1.0 means every such word is in the cited text, 0.0 means none is. An answer
    with no content words scores 0.0. This is a proxy: it cannot tell a true
    paraphrase from a false one, but an answer that uses words the sources never
    mention is a good sign of a made-up one.
    """
    answer_words = _words(answer) - STOPWORDS
    if not answer_words:
        return 0.0
    chunk_words: set[str] = set()
    for chunk in chunks:
        chunk_words |= _words(chunk)
    return len(answer_words & chunk_words) / len(answer_words)


# --- scoring -------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    """What running one question produced: a response, or the error that stopped it."""

    question: GoldenQuestion
    response: AskResponse | None
    error: str | None
    latency_seconds: float


@dataclass(frozen=True)
class Score:
    """The checks for one question. None means the check does not apply to it."""

    question: GoldenQuestion
    got: Literal["answered", "refused", "error"]
    answer: str | None
    cited: list[str]
    error: str | None
    latency_seconds: float
    refusal_ok: bool
    citation_ok: bool | None
    grounded_ok: bool | None
    overlap: float | None

    @property
    def failed(self) -> list[str]:
        checks = (
            ("refusal", self.refusal_ok),
            ("citation", self.citation_ok),
            ("groundedness", self.grounded_ok),
        )
        return [name for name, ok in checks if ok is False]

    @property
    def passed(self) -> bool:
        return not self.failed


def score_outcome(outcome: Outcome) -> Score:
    """Apply the three checks to one question.

    Citation and groundedness only apply to questions that should be answered.
    A question that should have been answered but was refused, or hit an error,
    fails all three: there was nothing to cite and nothing to be grounded.
    """
    asked = outcome.question
    response = outcome.response
    should_answer = asked.expect == "answer"

    if response is None:
        return Score(
            question=asked,
            got="error",
            answer=None,
            cited=[],
            error=outcome.error,
            latency_seconds=outcome.latency_seconds,
            refusal_ok=False,
            citation_ok=False if should_answer else None,
            grounded_ok=False if should_answer else None,
            overlap=None,
        )

    refused = not response.grounded
    cited = list(dict.fromkeys(item.source for item in response.sources))
    citation_ok: bool | None = None
    grounded_ok: bool | None = None
    share: float | None = None
    if should_answer:
        citation_ok = asked.source in cited
        if refused:
            grounded_ok = False
        else:
            share = overlap(response.answer, [item.content for item in response.sources])
            grounded_ok = share >= GROUNDEDNESS_THRESHOLD

    return Score(
        question=asked,
        got="refused" if refused else "answered",
        answer=response.answer,
        cited=cited,
        error=None,
        latency_seconds=outcome.latency_seconds,
        refusal_ok=refused != should_answer,
        citation_ok=citation_ok,
        grounded_ok=grounded_ok,
        overlap=share,
    )


@dataclass(frozen=True)
class Totals:
    questions: int
    answerable: int
    refusal_passed: int
    citation_passed: int
    grounded_passed: int
    passed: int
    errors: int
    mean_latency: float
    max_latency: float


def summarize(scores: Sequence[Score]) -> Totals:
    latencies = [score.latency_seconds for score in scores]
    return Totals(
        questions=len(scores),
        answerable=sum(1 for score in scores if score.question.expect == "answer"),
        refusal_passed=sum(1 for score in scores if score.refusal_ok),
        citation_passed=sum(1 for score in scores if score.citation_ok),
        grounded_passed=sum(1 for score in scores if score.grounded_ok),
        passed=sum(1 for score in scores if score.passed),
        errors=sum(1 for score in scores if score.got == "error"),
        mean_latency=sum(latencies) / len(latencies) if latencies else 0.0,
        max_latency=max(latencies, default=0.0),
    )


def summary_lines(totals: Totals) -> list[str]:
    """The totals as plain lines for the console."""
    return [
        f"refusal correct: {totals.refusal_passed}/{totals.questions}",
        f"citation correct: {totals.citation_passed}/{totals.answerable}",
        f"grounded: {totals.grounded_passed}/{totals.answerable}",
        f"every check passed: {totals.passed}/{totals.questions}",
        f"errors (no response): {totals.errors}",
    ]


# --- running -------------------------------------------------------------------


def run_golden(
    questions: Sequence[GoldenQuestion],
    ask: Ask,
    *,
    pause_seconds: float = DEFAULT_PAUSE_SECONDS,
    attempts: int = ATTEMPTS_PER_QUESTION,
    retry_wait_seconds: float = RETRY_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.perf_counter,
    progress: Callable[[str], None] | None = None,
) -> list[Outcome]:
    """Ask every question as its own user and record what came back, in order.

    A failing model call is tried again after retry_wait_seconds, up to attempts
    times in all; if it still fails, the error is recorded as that question's
    outcome and the run goes on. A missing API key, or any failure that is not
    the model's (the database, for example), stops the whole run, because every
    remaining question would fail the same way. The latency is that of the last
    attempt only, not the waits.
    """
    report = progress or (lambda line: None)
    outcomes: list[Outcome] = []
    for number, asked in enumerate(questions, start=1):
        if number > 1 and pause_seconds > 0:
            sleep(pause_seconds)
        outcome = _ask_with_retries(asked, ask, attempts, retry_wait_seconds, sleep, clock)
        outcomes.append(outcome)
        score = score_outcome(outcome)
        verdict = "pass" if score.passed else "FAIL"
        report(
            f"{number}/{len(questions)} {verdict} {score.got} "
            f"{score.latency_seconds:.1f}s  {asked.question}",
        )
    return outcomes


def _ask_with_retries(
    asked: GoldenQuestion,
    ask: Ask,
    attempts: int,
    retry_wait_seconds: float,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> Outcome:
    message = ""
    latency = 0.0
    for attempt in range(1, max(attempts, 1) + 1):
        started = clock()
        try:
            response = ask(asked.question, asked.user)
        except ProviderNotConfigured:
            raise
        except LLMError as exc:
            latency = clock() - started
            message = str(exc)
            if attempt < attempts:
                sleep(retry_wait_seconds)
            continue
        return Outcome(asked, response, None, clock() - started)
    return Outcome(asked, None, message, latency)


# --- the report ----------------------------------------------------------------


def _line(text: str) -> str:
    """One line of text: whitespace collapsed, so it fits a table cell or heading."""
    return " ".join(text.split())


def _cell(text: str) -> str:
    return _line(text).replace("|", "\\|")


def _mark(ok: bool | None) -> str:
    if ok is None:
        return "-"
    return "pass" if ok else "FAIL"


def _rate(passed: int, of: int) -> str:
    return f"{round(100 * passed / of)}%" if of else "-"


def render_report(
    scores: Sequence[Score],
    *,
    generated_on: date,
    model: str,
) -> str:
    """The Markdown report: totals, one row per question, then the worst failures."""
    totals = summarize(scores)
    refused_expected = totals.questions - totals.answerable
    lines = [
        "# Eval report",
        "",
        f"Run on {generated_on.isoformat()} with model {model}.",
        "",
        f"{totals.questions} questions ({totals.answerable} answerable, {refused_expected} to refuse). "
        f"Groundedness threshold: {GROUNDEDNESS_THRESHOLD:.2f}. Maximum distance: {MAX_DISTANCE}.",
        "",
        "## Totals",
        "",
        "| Check | Passed | Of | Rate |",
        "| --- | --- | --- | --- |",
        f"| Refusal correct | {totals.refusal_passed} | {totals.questions} "
        f"| {_rate(totals.refusal_passed, totals.questions)} |",
        f"| Citation correct | {totals.citation_passed} | {totals.answerable} "
        f"| {_rate(totals.citation_passed, totals.answerable)} |",
        f"| Grounded (overlap >= {GROUNDEDNESS_THRESHOLD:.2f}) | {totals.grounded_passed} "
        f"| {totals.answerable} | {_rate(totals.grounded_passed, totals.answerable)} |",
        "",
        f"Questions with every check passed: {totals.passed} of {totals.questions}",
        f"Latency: mean {totals.mean_latency:.1f} s, max {totals.max_latency:.1f} s",
        f"Errors (no response): {totals.errors}",
        "",
        "## Per question",
        "",
        "| # | Question | Expected | Got | Refusal | Citation | Grounded | Overlap | Latency |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for number, score in enumerate(scores, start=1):
        share = "-" if score.overlap is None else f"{score.overlap:.2f}"
        lines.append(
            f"| {number} | {_cell(score.question.question)} | {score.question.expect} | {score.got} "
            f"| {_mark(score.refusal_ok)} | {_mark(score.citation_ok)} | {_mark(score.grounded_ok)} "
            f"| {share} | {score.latency_seconds:.1f} s |",
        )

    lines += ["", "## Worst failures", ""]
    lines += _failure_section(scores)
    return "\n".join(lines) + "\n"


def _failure_section(scores: Sequence[Score]) -> list[str]:
    failing = [(number, score) for number, score in enumerate(scores, start=1) if not score.passed]
    if not failing:
        return ["No failing questions."]

    # Most failed checks first; among equals, the least grounded answer first.
    failing.sort(key=lambda item: (-len(item[1].failed), -1 if item[1].overlap is None else item[1].overlap, item[0]))
    shown = failing[:WORST_FAILURES_SHOWN]
    lines = [f"{len(failing)} of {len(scores)} questions failed. Showing the worst {len(shown)}."]
    for number, score in shown:
        asked = score.question
        expected = "refuse" if asked.expect == "refuse" else f"answer, citing {asked.source}"
        lines += [
            "",
            f"### {number}. {_line(asked.question)}",
            "",
            f"- Expected: {expected}",
            f"- Got: {score.got}",
            f"- Cited: {', '.join(score.cited) if score.cited else 'none'}",
            f"- Failed checks: {', '.join(score.failed)}",
            f"- Overlap: {'n/a' if score.overlap is None else f'{score.overlap:.2f}'}",
        ]
        if score.error is not None:
            lines.append(f"- Error: {_line(score.error)}")
        if score.answer is not None:
            lines += ["", "Answer:", ""]
            lines += [f"> {part}" if part else ">" for part in score.answer.splitlines()]
    return lines
