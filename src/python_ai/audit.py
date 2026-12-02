"""The audit log: one row for every decision about a proposal.

The rows are only ever added. Nothing in the code updates or deletes one. Each
row says who, when, which proposal (as it was written then), what was decided,
and the result or the error. The error text is always one of the fixed messages
the API already shows the user, so a token or a response body cannot end up here.

    proposed   the agent drafted a proposal and it was stored for approval
    executed   a person approved it and the issue was created
    rejected   a person said no; nothing was sent
    failed     a person approved it and the GitHub call did not work
    refused    the allow-check turned something away; nothing was stored or sent

There are two logs with the same behaviour: one in memory, used by tests, and
one in the audit_log table in Postgres, used by the API.
"""

import copy
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, TypeAdapter

AuditDecision = Literal["proposed", "executed", "rejected", "failed", "refused"]

_DECISION = TypeAdapter(AuditDecision)


class AuditEntry(BaseModel):
    """One row of the log. Read-only."""

    model_config = ConfigDict(frozen=True)

    id: int
    ts: datetime
    user: str
    # The proposal as it was at the time, with its id. None when there is none to show.
    proposal: dict[str, Any] | None
    decision: AuditDecision
    result: dict[str, Any] | None
    error: str | None


class AuditLog(Protocol):
    def record(
        self,
        user: str,
        decision: AuditDecision,
        *,
        proposal: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> AuditEntry:
        """Add a row. An unknown decision is refused and nothing is added."""

    def list_for(self, user: str) -> list[AuditEntry]:
        """The user's own rows, oldest first."""


class InMemoryAuditLog:
    """Rows held in this process only. They are gone when it restarts."""

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []
        self._lock = threading.Lock()

    def record(
        self,
        user: str,
        decision: AuditDecision,
        *,
        proposal: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> AuditEntry:
        with self._lock:
            entry = AuditEntry(
                id=len(self._entries) + 1,
                ts=datetime.now(UTC),
                user=user,
                proposal=copy.deepcopy(proposal),
                decision=decision,
                result=copy.deepcopy(result),
                error=error,
            )
            self._entries.append(entry)
        return entry.model_copy(deep=True)

    def list_for(self, user: str) -> list[AuditEntry]:
        with self._lock:
            return [entry.model_copy(deep=True) for entry in self._entries if entry.user == user]


class PgAuditLog:
    """The audit_log table in Postgres.

    The caller owns the connection. Each method commits when it is done, or
    rolls back and raises.
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def record(
        self,
        user: str,
        decision: AuditDecision,
        *,
        proposal: dict[str, Any] | None = None,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> AuditEntry:
        _DECISION.validate_python(decision)
        with self._transaction():
            row = self._conn.execute(
                'INSERT INTO audit_log ("user", proposal, decision, result, error) '
                "VALUES (%s, %s, %s, %s, %s) RETURNING id, ts",
                (user, _json(proposal), decision, _json(result), error),
            ).fetchone()
        if row is None:
            raise RuntimeError("the audit row was not stored")
        return AuditEntry(
            id=row[0],
            ts=row[1],
            user=user,
            proposal=proposal,
            decision=decision,
            result=result,
            error=error,
        )

    def list_for(self, user: str) -> list[AuditEntry]:
        with self._transaction():
            rows = self._conn.execute(
                'SELECT id, ts, "user", proposal, decision, result, error '
                'FROM audit_log WHERE "user" = %s ORDER BY id',
                (user,),
            ).fetchall()
        return [
            AuditEntry(id=id_, ts=ts, user=owner, proposal=proposal, decision=decision, result=result, error=error)
            for id_, ts, owner, proposal, decision, result, error in rows
        ]

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            yield
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise


def _json(value: dict[str, Any] | None) -> Jsonb | None:
    return None if value is None else Jsonb(value)
