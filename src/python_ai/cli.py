"""Command line for the document store.

    python -m python_ai.cli migrate
    python -m python_ai.cli ingest [--corpus corpus] [--owner public]
    python -m python_ai.cli search "how do fixtures work" [-k 5] [--owner public]

Settings come from the environment and from a .env file in the current folder.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

import psycopg.errors

from python_ai.db import (
    DEFAULT_OWNER,
    DatabaseUnavailable,
    MissingDatabaseUrl,
    add_owner_column,
    connect,
    load_db_settings,
    migrate,
)
from python_ai.ingest import ingest, read_corpus
from python_ai.llm import LLMError, ProviderNotConfigured
from python_ai.providers.gemini import EMBED_PAUSE_SECONDS, GeminiProvider
from python_ai.search import DEFAULT_K, format_hit, search
from python_ai.settings import load_env_file, load_settings
from python_ai.store import PgStore

DEFAULT_CORPUS = "corpus"


def _positive_int(raw: str) -> int:
    try:
        value = int(raw)
    except ValueError:
        raise argparse.ArgumentTypeError("must be a whole number") from None
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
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
        help="create the chunks table if it does not exist, or add the owner column to an older one",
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
    return parser


def _migrate(env: Mapping[str, str]) -> int:
    db_settings = load_db_settings(env)
    provider = GeminiProvider(load_settings(env))
    with connect(db_settings) as conn:
        created = migrate(conn, provider.embed)
        upgraded = add_owner_column(conn)
    print("created the chunks table" if created else "the chunks table already exists")
    if upgraded:
        print(f"added the owner column; existing chunks now belong to '{DEFAULT_OWNER}'")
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


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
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
        return _search(env, args.query, args.k, args.owner)
    except ProviderNotConfigured:
        return _fail("LLM_API_KEY is not set. Add it to .env.")
    except (MissingDatabaseUrl, DatabaseUnavailable, LLMError, FileNotFoundError) as exc:
        return _fail(str(exc))
    except psycopg.errors.UndefinedTable:
        return _fail("The chunks table does not exist. Run the migrate command first.")


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
