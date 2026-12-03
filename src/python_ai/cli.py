"""Command line for the document store.

    python -m python_ai.cli migrate
    python -m python_ai.cli ingest [--corpus corpus] [--owner public]
    python -m python_ai.cli search "how do fixtures work" [-k 5] [--owner public]
    python -m python_ai.cli eval [--golden evals/golden.json] [--report evals/report.md]
                                 [--results evals/results.json] [--check]

Settings come from the environment and from a .env file in the current folder.
"""

import argparse
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import date
from pathlib import Path

import psycopg.errors

from python_ai.ask import answer_question
from python_ai.db import (
    DEFAULT_OWNER,
    DatabaseUnavailable,
    MissingDatabaseUrl,
    add_owner_column,
    connect,
    create_agent_tables,
    load_db_settings,
    migrate,
)
from python_ai.evals import (
    DEFAULT_PAUSE_SECONDS,
    Delta,
    EvalResults,
    GoldenQuestion,
    GoldenSetError,
    Outcome,
    ResultsError,
    build_results,
    compute_delta,
    delta_lines,
    kind_lines,
    load_golden_set,
    load_results,
    render_report,
    run_golden,
    score_outcome,
    summarize,
    summary_lines,
    write_results,
)
from python_ai.ingest import ingest, read_corpus
from python_ai.llm import LLMError, ProviderNotConfigured
from python_ai.providers.gemini import EMBED_PAUSE_SECONDS, GeminiProvider
from python_ai.schemas import AskResponse
from python_ai.search import DEFAULT_K, Hit, format_hit, search
from python_ai.settings import load_env_file, load_settings
from python_ai.store import PgStore

DEFAULT_CORPUS = "corpus"
DEFAULT_GOLDEN = "evals/golden.json"
DEFAULT_REPORT = "evals/report.md"
DEFAULT_RESULTS = "evals/results.json"

# Runs the questions through the ask path and returns what came back:
# (questions, seconds to wait between questions) -> one outcome per question.
EvalRunner = Callable[[Sequence[GoldenQuestion], float], list[Outcome]]


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def _non_negative_seconds(raw: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a number") from None
    if not value >= 0:
        raise argparse.ArgumentTypeError("must not be negative")
    return value


def _owner(raw: str) -> str:
    owner = raw.strip()
    if not owner:
        raise argparse.ArgumentTypeError("must not be blank")
    return owner


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m python_ai.cli")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser(
        "migrate",
        help=(
            "create the chunks table if it does not exist, or add the owner column to an older one, "
            "and create the proposals and audit_log tables"
        ),
    )

    ingest_parser = commands.add_parser("ingest", help="chunk, embed and store the corpus")
    ingest_parser.add_argument("--corpus", default=DEFAULT_CORPUS, help="folder of .md files")
    ingest_parser.add_argument(
        "--owner",
        type=_owner,
        default=DEFAULT_OWNER,
        help=f"who the chunks belong to (default: {DEFAULT_OWNER})",
    )

    search_parser = commands.add_parser("search", help="find the chunks closest to a query")
    search_parser.add_argument("query")
    search_parser.add_argument("-k", type=_positive_int, default=DEFAULT_K, help="how many chunks")
    search_parser.add_argument(
        "--owner",
        type=_owner,
        default=DEFAULT_OWNER,
        help=f"whose chunks to search (default: {DEFAULT_OWNER})",
    )

    eval_parser = commands.add_parser(
        "eval",
        help="run the golden questions through the ask path and write the results and a scored report",
    )
    eval_parser.add_argument("--golden", default=DEFAULT_GOLDEN, help="the golden set file")
    eval_parser.add_argument("--report", default=DEFAULT_REPORT, help="where to write the Markdown report")
    eval_parser.add_argument(
        "--results",
        default=DEFAULT_RESULTS,
        help=f"the machine-readable results; the previous ones are what a run is compared with (default: {DEFAULT_RESULTS})",
    )
    eval_parser.add_argument(
        "--check",
        action="store_true",
        help=(
            "write nothing; exit with code 1 if a question that passed in the results file now fails. "
            "Run without --check to refresh the results"
        ),
    )
    eval_parser.add_argument(
        "--corpus",
        default=DEFAULT_CORPUS,
        help="folder of .md files, used to check the golden set's source names",
    )
    eval_parser.add_argument(
        "--pause",
        type=_non_negative_seconds,
        default=DEFAULT_PAUSE_SECONDS,
        help=f"seconds to wait between questions (default: {DEFAULT_PAUSE_SECONDS:g})",
    )
    return parser


def _migrate(env: Mapping[str, str]) -> int:
    db_settings = load_db_settings(env)
    provider = GeminiProvider(load_settings(env))
    with connect(db_settings) as conn:
        created = migrate(conn, provider.embed)
        upgraded = add_owner_column(conn)
        agent_tables = create_agent_tables(conn)
    print("created the chunks table" if created else "the chunks table already exists")
    if upgraded:
        print(f"added the owner column; existing chunks now belong to '{DEFAULT_OWNER}'")
    print(
        "created the proposals and audit_log tables"
        if agent_tables
        else "the proposals and audit_log tables already exist"
    )
    return 0


def _ingest(env: Mapping[str, str], corpus: str, owner: str) -> int:
    db_settings = load_db_settings(env)
    files = read_corpus(Path(corpus))
    provider = GeminiProvider(load_settings(env))
    embed = provider.paced_embedder(EMBED_PAUSE_SECONDS)
    with connect(db_settings) as conn:
        summary = ingest(
            files,
            PgStore(conn),
            embed,
            owner=owner,
            progress=lambda line: print(line, flush=True),
        )
    for line in summary.lines():
        print(line)
    return 0


def _search(env: Mapping[str, str], query: str, k: int, owner: str) -> int:
    db_settings = load_db_settings(env)
    provider = GeminiProvider(load_settings(env))
    with connect(db_settings) as conn:
        hits = search(PgStore(conn), provider.embed, query, k, owner=owner)
    if not hits:
        print("no chunks stored yet; run ingest first")
    for hit in hits:
        print(format_hit(hit))
    return 0


def _live_runner(env: Mapping[str, str]) -> EvalRunner:
    """The run against the real database and model. A missing DATABASE_URL fails here, early."""
    db_settings = load_db_settings(env)
    provider = GeminiProvider(load_settings(env))

    def run(questions: Sequence[GoldenQuestion], pause: float) -> list[Outcome]:
        with connect(db_settings) as conn:
            store = PgStore(conn)

            def retrieve(question: str, user: str, k: int) -> list[Hit]:
                return search(store, provider.embed, question, k, owner=user)

            def ask(question: str, user: str) -> AskResponse:
                return answer_question(question, user, DEFAULT_K, retrieve=retrieve, provider=provider)

            return run_golden(
                questions,
                ask,
                pause_seconds=pause,
                progress=lambda line: print(line, flush=True),
            )

    return run


def _previous_results(path: Path, check: bool) -> EvalResults | None:
    """The results a run is compared with: the file on disk, before this run replaces it.

    A plain run copes with a missing file (there is nothing to compare with) and
    with a broken one (it is replaced, with a warning). A check cannot: without a
    baseline it has nothing to check against, so it stops before any model call.
    """
    if not path.exists():
        if check:
            raise ResultsError(
                f"There are no results to check against: {path} does not exist. "
                "Run the eval without --check first and commit the file.",
            )
        return None
    try:
        return load_results(path)
    except ResultsError as exc:
        if check:
            raise
        print(f"warning: not comparing with {path}: {exc}", file=sys.stderr)
        return None


def _check(delta: Delta | None, results_path: Path) -> int:
    """The regression gate: 1 if a question that passed in the previous results fails now."""
    if delta is None:
        raise ResultsError(f"There are no results to check against: {results_path} does not exist.")
    regressions = delta.regressions
    if regressions:
        noun = "question" if len(regressions) == 1 else "questions"
        return _fail(f"regression check failed: {len(regressions)} {noun} that passed in {results_path} now fail.")
    print(f"regression check passed: nothing that passed in {results_path} fails now")
    return 0


def _eval(env: Mapping[str, str], args: argparse.Namespace, runner: EvalRunner | None) -> int:
    run = runner if runner is not None else _live_runner(env)
    known_sources = {file.name for file in read_corpus(Path(args.corpus))}
    questions = load_golden_set(Path(args.golden), known_sources=known_sources)
    results_path = Path(args.results)
    previous = _previous_results(results_path, args.check)

    outcomes = run(questions, args.pause)

    scores = [score_outcome(outcome) for outcome in outcomes]
    results = build_results(scores, generated_on=date.today(), model=load_settings(env).model)

    print()
    for line in summary_lines(summarize(scores)):
        print(line)
    print("every check passed, by kind:")
    for line in kind_lines(results.by_kind):
        print(f"  {line}")
    delta = compute_delta(previous, results) if previous is not None else None
    if delta is not None:
        print()
        for line in delta_lines(delta):
            print(line)

    if args.check:
        # The check writes nothing, so a failing run never becomes the new baseline.
        return _check(delta, results_path)

    write_results(results_path, results)
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(render_report(results, previous), encoding="utf-8", newline="\n")
    print(f"results written to {args.results}")
    print(f"report written to {args.report}")
    return 0


def main(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
    *,
    runner: EvalRunner | None = None,
) -> int:
    """Run one command. A runner replaces the live eval run, so tests need no network."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "search" and not args.query.strip():
        parser.error("the query is empty")

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # Documents can hold characters the console cannot show.
            stream.reconfigure(errors="replace")

    if env is None:
        load_env_file(Path(".env"))
        env = os.environ

    try:
        if args.command == "migrate":
            return _migrate(env)
        if args.command == "ingest":
            return _ingest(env, args.corpus, args.owner)
        if args.command == "eval":
            return _eval(env, args, runner)
        return _search(env, args.query, args.k, args.owner)
    except ProviderNotConfigured:
        return _fail("LLM_API_KEY is not set. Add it to .env.")
    except (
        MissingDatabaseUrl,
        DatabaseUnavailable,
        LLMError,
        FileNotFoundError,
        GoldenSetError,
        ResultsError,
    ) as exc:
        return _fail(str(exc))
    except psycopg.errors.UndefinedTable:
        return _fail("The chunks table does not exist. Run the migrate command first.")


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
