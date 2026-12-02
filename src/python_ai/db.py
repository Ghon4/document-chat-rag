import os
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import psycopg

# Neon scales to zero when idle, so the first connection after a pause can be slow.
CONNECT_TIMEOUT_SECONDS = 15
RETRY_DELAY_SECONDS = 1.0

SCHEMA_PATH = Path(__file__).with_name("sql") / "schema.sql"
OWNER_UPGRADE_PATH = Path(__file__).with_name("sql") / "add_owner.sql"
AGENT_TABLES_PATH = Path(__file__).with_name("sql") / "agent_tables.sql"
DIMENSION_PLACEHOLDER = "{{dimension}}"

# Who owns chunks when no owner is given. The SQL files use the same value.
DEFAULT_OWNER = "public"

Embedder = Callable[[list[str]], list[list[float]]]


class MissingDatabaseUrl(Exception):
    """DATABASE_URL is not set."""


class DatabaseUnavailable(Exception):
    """The database could not be reached."""


@dataclass(frozen=True)
class DbSettings:
    database_url: str = field(repr=False)


def load_db_settings(env: Mapping[str, str] | None = None) -> DbSettings:
    """Read DATABASE_URL from the environment (or the mapping passed in)."""
    env = os.environ if env is None else env
    url = (env.get("DATABASE_URL") or "").strip()
    if not url:
        raise MissingDatabaseUrl(
            "DATABASE_URL is not set. Add it to .env, for example "
            "DATABASE_URL=postgresql://user:password@host/dbname?sslmode=require",
        )
    return DbSettings(database_url=url)


def connect(
    settings: DbSettings,
    *,
    connector: Callable[..., Any] = psycopg.connect,
    sleep: Callable[[float], None] = time.sleep,
) -> psycopg.Connection:
    """Open a connection, trying a second time if the first attempt fails."""
    for attempt in (1, 2):
        try:
            return connector(
                settings.database_url,
                connect_timeout=CONNECT_TIMEOUT_SECONDS,
            )
        except psycopg.OperationalError:
            if attempt == 2:
                break
            sleep(RETRY_DELAY_SECONDS)
    # The driver's message can include the host and user, so it is not passed on.
    raise DatabaseUnavailable(
        "Could not connect to the database. Check DATABASE_URL and that the "
        "database is running, then try again.",
    ) from None


def load_schema_template() -> str:
    return SCHEMA_PATH.read_text(encoding="utf-8")


def load_owner_upgrade() -> str:
    return OWNER_UPGRADE_PATH.read_text(encoding="utf-8")


def load_agent_tables() -> str:
    return AGENT_TABLES_PATH.read_text(encoding="utf-8")


def render_schema(template: str, dimension: int) -> str:
    if dimension < 1:
        raise ValueError("the vector dimension must be at least 1")
    return template.replace(DIMENSION_PLACEHOLDER, str(dimension))


def probe_dimension(embed: Embedder) -> int:
    """Embed one short text and return the length of the vector that comes back."""
    vector = embed(["dimension probe"])[0]
    if not vector:
        raise ValueError("the embedding model returned an empty vector")
    return len(vector)


def migrate(conn: psycopg.Connection, embed: Embedder) -> bool:
    """Create the chunks table if it is missing. Returns True if it was created."""
    row = conn.execute(
        "SELECT to_regclass(current_schema() || '.chunks') IS NOT NULL",
    ).fetchone()
    if row is not None and row[0]:
        return False
    conn.execute(render_schema(load_schema_template(), probe_dimension(embed)))
    conn.commit()
    return True


def create_agent_tables(conn: psycopg.Connection) -> bool:
    """Create the proposals and audit_log tables if either is missing.

    Returns True if the SQL ran, False if both tables were already there. The
    SQL is safe to run again, so a half-created set is completed.
    """
    row = conn.execute(
        "SELECT to_regclass(current_schema() || '.proposals') IS NOT NULL "
        "AND to_regclass(current_schema() || '.audit_log') IS NOT NULL",
    ).fetchone()
    if row is not None and row[0]:
        return False
    conn.execute(load_agent_tables())
    conn.commit()
    return True


def add_owner_column(conn: psycopg.Connection) -> bool:
    """Give a chunks table from before owners existed its owner column.

    Existing rows become the default owner's. Returns True if the table was
    upgraded, False if it already had the column. The table must exist.
    """
    row = conn.execute(
        "SELECT EXISTS (SELECT 1 FROM pg_attribute "
        "WHERE attrelid = to_regclass(current_schema() || '.chunks') "
        "AND attname = 'owner' AND NOT attisdropped)",
    ).fetchone()
    if row is not None and row[0]:
        return False
    conn.execute(load_owner_upgrade())
    conn.commit()
    return True
