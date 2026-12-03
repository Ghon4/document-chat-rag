"""Scoring the ask path against a golden set of questions.

A run sends every golden question through the same code /ask uses and checks
three things without any model judging the result:

- refusal: the answer was refused exactly when the golden set says it should be;
- citation: for an answerable question, the expected source file is among the
  cited sources;
- groundedness: for an answerable question, enough of the answer's words appear
  in the chunks it cites (a rough proxy, see overlap).

Every question has a kind (direct, multi-part, near-miss, off-topic), so the
results can be read per kind.

A run is saved as results.json, the machine-readable record. The Markdown report
is generated from that file, together with the results of the previous run, so
a change in quality shows up as a change in the diff and in the report's delta
section. A regression is a question that passed in the previous results and
fails now.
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

from python_ai.ask import MAX_DISTANCE, Retrieval
from python_ai.llm import LLMError, ProviderNotConfigured
from python_ai.schemas import AskResponse

# What a question is testing:
#   direct      one document answers it
#   multi-part  compound phrasing; the answer is still in the corpus
#   near-miss   about a covered tool (FastAPI, Pydantic, pytest, uv) but asks for
#               something the corpus lacks, so the words match and no answer exists
#   off-topic   nothing to do with the corpus
Kind = Literal["direct", "multi-part", "near-miss", "off-topic"]
KINDS: tuple[Kind, ...] = ("direct", "multi-part", "near-miss", "off-topic")
ANSWER_KINDS: frozenset[Kind] = frozenset({"direct", "multi-part"})

# The golden set may grow but not shrink below this, so questions cannot be
# dropped quietly, and every kind keeps a few questions.
MIN_QUESTIONS = 50
MIN_PER_KIND = 5

# Bump when the shape of results.json changes.
RESULTS_VERSION: Literal[1] = 1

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
    kind: Kind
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

    @model_validator(mode="after")
    def kind_goes_with_expectation(self) -> Self:
        wanted = "answer" if self.kind in ANSWER_KINDS else "refuse"
        if self.expect != wanted:
            raise ValueError(f"kind {self.kind!r} goes with expect {wanted!r}, not {self.expect!r}")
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
    hold at least MIN_QUESTIONS questions, at least MIN_PER_KIND of each kind,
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

    if len(questions) < MIN_QUESTIONS:
        raise GoldenSetError(
            f"The golden set must have at least {MIN_QUESTIONS} questions, found {len(questions)}.",
        )
    for kind in KINDS:
        found = sum(1 for item in questions if item.kind == kind)
        if found < MIN_PER_KIND:
            raise GoldenSetError(
                f"The golden set must have at least {MIN_PER_KIND} {kind} questions, found {found}.",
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
    def kind(self) -> Kind:
        return self.question.kind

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


class Totals(BaseModel):
    """Counts over some questions: all of them, or those of one kind."""

    model_config = ConfigDict(extra="forbid", frozen=True)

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
        mean_latency=round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
        max_latency=round(max(latencies, default=0.0), 2),
    )


def summarize_by_kind(scores: Sequence[Score]) -> dict[Kind, Totals]:
    """Totals for each kind that has questions, in the order of KINDS."""
    return {
        kind: summarize([score for score in scores if score.kind == kind])
        for kind in KINDS
        if any(score.kind == kind for score in scores)
    }


def summary_lines(totals: Totals) -> list[str]:
    """The totals as plain lines for the console."""
    return [
        f"refusal correct: {totals.refusal_passed}/{totals.questions}",
        f"citation correct: {totals.citation_passed}/{totals.answerable}",
        f"grounded: {totals.grounded_passed}/{totals.answerable}",
        f"every check passed: {totals.passed}/{totals.questions}",
        f"errors (no response): {totals.errors}",
    ]


def kind_lines(by_kind: dict[Kind, Totals]) -> list[str]:
    """One console line per kind: questions that passed every check, over its questions."""
    return [f"{kind}: {totals.passed}/{totals.questions}" for kind, totals in by_kind.items()]


# --- showing what was retrieved --------------------------------------------------

HEADING_CHARS = 80

# "# Title" to "###### Title". A code comment such as "#> hello" is not one.
_MARKDOWN_HEADING = re.compile(r"#{1,6}\s")


def chunk_heading(content: str) -> str:
    """A short label for a chunk: its first Markdown heading, else its first line.

    Chunks are cut on paragraph breaks, so a chunk may start in the middle of a
    section and only have its heading further down, or have none at all.
    """
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    heading = next((line for line in lines if _MARKDOWN_HEADING.match(line)), lines[0] if lines else "")
    heading = _line(heading)
    if len(heading) > HEADING_CHARS:
        heading = heading[: HEADING_CHARS - 3].rstrip() + "..."
    return heading


def retrieval_lines(question: str, retrieval: Retrieval) -> list[str]:
    """What retrieval found for one question, as plain lines for the console.

    The question, the parts it was split into, then every merged chunk, closest
    first: distance, source#chunk, heading, and the searches that found it.
    A chunk further than MAX_DISTANCE is marked, because it never reaches the model.
    """
    lines = [f"question: {_line(question)}"]
    if len(retrieval.parts) < 2:
        lines.append("  not split")
    else:
        lines.append(f"  split into {len(retrieval.parts)} parts:")
        lines += [f"    part {number}: {_line(part)}" for number, part in enumerate(retrieval.parts, start=1)]

    sent = sum(1 for hit in retrieval.hits if hit.distance <= MAX_DISTANCE)
    if not retrieval.hits:
        lines.append("  no chunks retrieved")
        return lines
    lines.append(f"  {len(retrieval.hits)} chunks retrieved, {sent} sent to the model:")
    for hit in retrieval.hits:
        found_by = [
            search.label
            for search in retrieval.searches
            if any((other.source, other.chunk_index) == (hit.source, hit.chunk_index) for other in search.hits)
        ]
        note = "" if hit.distance <= MAX_DISTANCE else "  (further than the limit, not sent)"
        lines.append(
            f"    {hit.distance:.4f}  {hit.source}#{hit.chunk_index}  {chunk_heading(hit.content)}"
            f"  <- {', '.join(found_by)}{note}",
        )
    return lines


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


# --- the results file ----------------------------------------------------------


class ResultsError(ValueError):
    """The results file is missing or wrong. The message is safe to print."""


class QuestionResult(BaseModel):
    """One question as saved in results.json: what was asked, what came back, how it scored."""

    model_config = ConfigDict(extra="forbid")

    question: str
    user: str
    kind: Kind
    expect: Literal["answer", "refuse"]
    source: str | None
    got: Literal["answered", "refused", "error"]
    passed: bool
    # The names of the checks that failed. Empty exactly when passed is true.
    failed: list[str]
    refusal_ok: bool
    citation_ok: bool | None
    grounded_ok: bool | None
    overlap: float | None
    cited: list[str]
    latency_seconds: float
    error: str | None
    answer: str | None

    @model_validator(mode="after")
    def passed_agrees_with_failed(self) -> Self:
        if self.passed == bool(self.failed):
            raise ValueError(f'"{self.question}" has passed={self.passed} but failed={self.failed}')
        return self


class EvalResults(BaseModel):
    """A whole run: the settings it ran with, the totals, and every question."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    generated_on: date
    model: str
    groundedness_threshold: float
    max_distance: float
    totals: Totals
    by_kind: dict[Kind, Totals]
    questions: list[QuestionResult]

    @model_validator(mode="after")
    def questions_are_unique(self) -> Self:
        seen: set[str] = set()
        for item in self.questions:
            if item.question in seen:
                raise ValueError(f'the question "{item.question}" appears twice')
            seen.add(item.question)
        return self


def _result_of(score: Score) -> QuestionResult:
    asked = score.question
    return QuestionResult(
        question=asked.question,
        user=asked.user,
        kind=asked.kind,
        expect=asked.expect,
        source=asked.source,
        got=score.got,
        passed=score.passed,
        failed=score.failed,
        refusal_ok=score.refusal_ok,
        citation_ok=score.citation_ok,
        grounded_ok=score.grounded_ok,
        overlap=None if score.overlap is None else round(score.overlap, 4),
        cited=score.cited,
        latency_seconds=round(score.latency_seconds, 2),
        error=score.error,
        answer=score.answer,
    )


def build_results(scores: Sequence[Score], *, generated_on: date, model: str) -> EvalResults:
    """The record of one run, in question order."""
    return EvalResults(
        version=RESULTS_VERSION,
        generated_on=generated_on,
        model=model,
        groundedness_threshold=GROUNDEDNESS_THRESHOLD,
        max_distance=MAX_DISTANCE,
        totals=summarize(scores),
        by_kind=summarize_by_kind(scores),
        questions=[_result_of(score) for score in scores],
    )


def results_text(results: EvalResults) -> str:
    """The text of results.json: indented JSON that ends with a newline."""
    return results.model_dump_json(indent=2) + "\n"


def write_results(path: Path, results: EvalResults) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(results_text(results), encoding="utf-8", newline="\n")


def load_results(path: Path) -> EvalResults:
    """Read and check a results file written by write_results."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ResultsError(f"Results file not found: {path}") from None
    try:
        data = json.loads(text)
    except ValueError:
        raise ResultsError(f"{path.name} is not valid JSON.") from None
    try:
        return EvalResults.model_validate(data)
    except ValidationError as exc:
        raise ResultsError(f"{path.name} is not a valid results file: {_describe(exc)}") from None


# --- comparing two runs --------------------------------------------------------


@dataclass(frozen=True)
class Delta:
    """What changed between a previous run and a current one. Questions are matched by their text."""

    previous_date: date
    previous_model: str
    new_passes: list[str]  # failed before, pass now
    new_failures: list[str]  # passed before, fail now
    still_passing: int
    still_failing: int
    added: list[str]  # not in the previous run
    added_passing: int
    removed: list[str]  # not in the current run

    @property
    def regressions(self) -> list[str]:
        """The questions that passed before and fail now. A new or removed question is never one."""
        return self.new_failures


def compute_delta(previous: EvalResults, current: EvalResults) -> Delta:
    before = {item.question: item.passed for item in previous.questions}
    now = {item.question: item.passed for item in current.questions}
    new_passes: list[str] = []
    new_failures: list[str] = []
    added: list[str] = []
    added_passing = 0
    still_passing = 0
    still_failing = 0
    for question, passed in now.items():
        if question not in before:
            added.append(question)
            added_passing += passed
        elif passed and not before[question]:
            new_passes.append(question)
        elif not passed and before[question]:
            new_failures.append(question)
        elif passed:
            still_passing += 1
        else:
            still_failing += 1
    return Delta(
        previous_date=previous.generated_on,
        previous_model=previous.model,
        new_passes=new_passes,
        new_failures=new_failures,
        still_passing=still_passing,
        still_failing=still_failing,
        added=added,
        added_passing=added_passing,
        removed=[question for question in before if question not in now],
    )


def delta_lines(delta: Delta) -> list[str]:
    """The delta as plain lines for the console. Failures are named, passes are counted."""
    lines = [
        f"compared with the run of {delta.previous_date.isoformat()} (model {delta.previous_model})",
        f"new passes: {len(delta.new_passes)}",
        f"new failures: {len(delta.new_failures)}",
    ]
    lines += [f"  - {_line(question)}" for question in delta.new_failures]
    lines.append(f"unchanged: {delta.still_passing} still passing, {delta.still_failing} still failing")
    if delta.added:
        lines.append(f"new questions: {len(delta.added)} ({delta.added_passing} passing)")
    if delta.removed:
        lines.append(f"removed questions: {len(delta.removed)}")
    return lines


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


def render_report(results: EvalResults, previous: EvalResults | None = None) -> str:
    """The Markdown report, generated from a run's results.

    It has the totals, the totals per kind, what changed since the previous
    results (if given), one row per question, and the worst failures.
    """
    totals = results.totals
    refused_expected = totals.questions - totals.answerable
    lines = [
        "# Eval report",
        "",
        f"Run on {results.generated_on.isoformat()} with model {results.model}.",
        "",
        f"{totals.questions} questions ({totals.answerable} answerable, {refused_expected} to refuse). "
        f"Groundedness threshold: {results.groundedness_threshold:.2f}. Maximum distance: {results.max_distance}.",
        "",
        "## Totals",
        "",
        "| Check | Passed | Of | Rate |",
        "| --- | --- | --- | --- |",
        f"| Refusal correct | {totals.refusal_passed} | {totals.questions} "
        f"| {_rate(totals.refusal_passed, totals.questions)} |",
        f"| Citation correct | {totals.citation_passed} | {totals.answerable} "
        f"| {_rate(totals.citation_passed, totals.answerable)} |",
        f"| Grounded (overlap >= {results.groundedness_threshold:.2f}) | {totals.grounded_passed} "
        f"| {totals.answerable} | {_rate(totals.grounded_passed, totals.answerable)} |",
        "",
        f"Questions with every check passed: {totals.passed} of {totals.questions}",
        f"Latency: mean {totals.mean_latency:.1f} s, max {totals.max_latency:.1f} s",
        f"Errors (no response): {totals.errors}",
        "",
        "## By kind",
        "",
        "| Kind | Questions | Every check passed | Rate |",
        "| --- | --- | --- | --- |",
    ]
    for kind, kind_totals in results.by_kind.items():
        lines.append(
            f"| {kind} | {kind_totals.questions} | {kind_totals.passed} "
            f"| {_rate(kind_totals.passed, kind_totals.questions)} |",
        )

    lines += ["", "## Change since the previous results", ""]
    lines += _delta_section(results, previous)

    lines += [
        "",
        "## Per question",
        "",
        "| # | Question | Expected | Got | Refusal | Citation | Grounded | Overlap | Latency |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for number, item in enumerate(results.questions, start=1):
        share = "-" if item.overlap is None else f"{item.overlap:.2f}"
        lines.append(
            f"| {number} | {_cell(item.question)} | {item.expect} | {item.got} "
            f"| {_mark(item.refusal_ok)} | {_mark(item.citation_ok)} | {_mark(item.grounded_ok)} "
            f"| {share} | {item.latency_seconds:.1f} s |",
        )

    lines += ["", "## Worst failures", ""]
    lines += _failure_section(results.questions)
    return "\n".join(lines) + "\n"


def _delta_section(results: EvalResults, previous: EvalResults | None) -> list[str]:
    if previous is None:
        return ["No previous results to compare against."]

    delta = compute_delta(previous, results)
    numbers = {item.question: number for number, item in enumerate(results.questions, start=1)}
    lines = [
        f"Compared with the run of {delta.previous_date.isoformat()} (model {delta.previous_model}).",
        "",
        f"New passes: {len(delta.new_passes)}",
    ]
    lines += [f"- #{numbers[question]} {_line(question)}" for question in delta.new_passes]
    lines += ["", f"New failures: {len(delta.new_failures)}"]
    lines += [f"- #{numbers[question]} {_line(question)}" for question in delta.new_failures]
    lines += ["", f"Unchanged: {delta.still_passing} still passing, {delta.still_failing} still failing"]
    if delta.added:
        lines += ["", f"New questions: {len(delta.added)} ({delta.added_passing} passing)"]
    if delta.removed:
        lines += ["", f"Removed questions: {len(delta.removed)}"]
        lines += [f"- {_line(question)}" for question in delta.removed]
    return lines


def _failure_section(questions: Sequence[QuestionResult]) -> list[str]:
    failing = [(number, item) for number, item in enumerate(questions, start=1) if not item.passed]
    if not failing:
        return ["No failing questions."]

    # Most failed checks first; among equals, the least grounded answer first.
    failing.sort(key=lambda entry: (-len(entry[1].failed), -1 if entry[1].overlap is None else entry[1].overlap, entry[0]))
    shown = failing[:WORST_FAILURES_SHOWN]
    lines = [f"{len(failing)} of {len(questions)} questions failed. Showing the worst {len(shown)}."]
    for number, item in shown:
        expected = "refuse" if item.expect == "refuse" else f"answer, citing {item.source}"
        lines += [
            "",
            f"### {number}. {_line(item.question)}",
            "",
            f"- Expected: {expected}",
            f"- Got: {item.got}",
            f"- Cited: {', '.join(item.cited) if item.cited else 'none'}",
            f"- Failed checks: {', '.join(item.failed)}",
            f"- Overlap: {'n/a' if item.overlap is None else f'{item.overlap:.2f}'}",
        ]
        if item.error is not None:
            lines.append(f"- Error: {_line(item.error)}")
        if item.answer is not None:
            lines += ["", "Answer:", ""]
            lines += [f"> {part}" if part else ">" for part in item.answer.splitlines()]
    return lines
