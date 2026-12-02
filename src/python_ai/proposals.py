"""Where checked proposals are kept, per user, with a one-way status.

This only records state. Nothing here sends anything anywhere: moving a proposal
to "executed" is bookkeeping, and the rules for which moves are allowed live in
policy.py. A proposal that belongs to someone else is reported exactly like one
that does not exist, so ids cannot be probed.

There are two stores with the same behaviour: one in memory, used by tests, and
one in the proposals table in Postgres, used by the API.
"""

import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Protocol

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict

from python_ai.policy import check_transition
from python_ai.schemas import ActionProposal, IssueResult, ProposalStatus


class StoredProposal(BaseModel):
    """A proposal as stored: who owns it and where it stands. Read-only."""

    model_config = ConfigDict(frozen=True)

    id: str
    user: str
    proposal: ActionProposal
    status: ProposalStatus
    # The issue GitHub created, once the proposal is executed.
    result: IssueResult | None = None
    # Why the last attempt failed, while the proposal is failed. A fixed message.
    error: str | None = None


class ProposalNotFound(Exception):
    """No proposal with that id belongs to that user."""


class ProposalStore(Protocol):
    def add(self, user: str, proposal: ActionProposal) -> StoredProposal:
        """Keep a new pending proposal for the user."""

    def get(self, user: str, proposal_id: str) -> StoredProposal:
        """The user's proposal, or ProposalNotFound."""

    def list_for(self, user: str) -> list[StoredProposal]:
        """The user's own proposals, oldest first."""

    def transition(
        self,
        user: str,
        proposal_id: str,
        new_status: ProposalStatus,
        *,
        result: IssueResult | None = None,
        error: str | None = None,
    ) -> StoredProposal:
        """Move the user's proposal to a new status, or raise.

        The result and the error replace whatever was stored, so a retry clears
        the old error. ProposalNotFound if it is not theirs, PolicyViolation if
        the move is not an allowed step. The check and the change happen together:
        of two callers making the same move, only one succeeds.
        """


class InMemoryProposalStore:
    """Proposals held in this process only. They are gone when it restarts."""

    def __init__(self) -> None:
        self._records: dict[str, StoredProposal] = {}
        # Requests run on worker threads, so a check and its update must not interleave.
        self._lock = threading.Lock()

    def add(self, user: str, proposal: ActionProposal) -> StoredProposal:
        record = StoredProposal(
            id=uuid.uuid4().hex,
            user=user,
            proposal=proposal.model_copy(deep=True),
            status="pending",
        )
        with self._lock:
            self._records[record.id] = record
        return _copy(record)

    def get(self, user: str, proposal_id: str) -> StoredProposal:
        with self._lock:
            return _copy(self._owned(user, proposal_id))

    def list_for(self, user: str) -> list[StoredProposal]:
        with self._lock:
            return [_copy(record) for record in self._records.values() if record.user == user]

    def transition(
        self,
        user: str,
        proposal_id: str,
        new_status: ProposalStatus,
        *,
        result: IssueResult | None = None,
        error: str | None = None,
    ) -> StoredProposal:
        with self._lock:
            record = self._owned(user, proposal_id)
            check_transition(record.status, new_status)
            updated = record.model_copy(update={"status": new_status, "result": result, "error": error})
            self._records[proposal_id] = updated
            return _copy(updated)

    def _owned(self, user: str, proposal_id: str) -> StoredProposal:
        record = self._records.get(proposal_id)
        if record is None or record.user != user:
            raise ProposalNotFound("Proposal not found.")
        return record


def _copy(record: StoredProposal) -> StoredProposal:
    """Hand out a copy, so a caller cannot change the stored proposal's text."""
    return record.model_copy(deep=True)


_COLUMNS = 'id, "user", proposal, status, issue_url, issue_number, error'


class PgProposalStore:
    """The proposals table in Postgres.

    Every query filters on the user, so another user's proposal is never read or
    changed. The caller owns the connection. Each method commits when it is done,
    or rolls back and raises.
    """

    def __init__(self, conn: psycopg.Connection) -> None:
        self._conn = conn

    def add(self, user: str, proposal: ActionProposal) -> StoredProposal:
        record = StoredProposal(
            id=uuid.uuid4().hex,
            user=user,
            proposal=proposal.model_copy(deep=True),
            status="pending",
        )
        with self._transaction():
            self._conn.execute(
                'INSERT INTO proposals (id, "user", proposal) VALUES (%s, %s, %s)',
                (record.id, user, Jsonb(record.proposal.model_dump())),
            )
        return record

    def get(self, user: str, proposal_id: str) -> StoredProposal:
        with self._transaction():
            row = self._conn.execute(
                f'SELECT {_COLUMNS} FROM proposals WHERE id = %s AND "user" = %s',
                (proposal_id, user),
            ).fetchone()
        if row is None:
            raise ProposalNotFound("Proposal not found.")
        return _record(row)

    def list_for(self, user: str) -> list[StoredProposal]:
        with self._transaction():
            rows = self._conn.execute(
                f'SELECT {_COLUMNS} FROM proposals WHERE "user" = %s ORDER BY created_at, id',
                (user,),
            ).fetchall()
        return [_record(row) for row in rows]

    def transition(
        self,
        user: str,
        proposal_id: str,
        new_status: ProposalStatus,
        *,
        result: IssueResult | None = None,
        error: str | None = None,
    ) -> StoredProposal:
        with self._transaction():
            # FOR UPDATE holds the row until the commit, so a second caller waits
            # here and then sees the new status instead of the old one.
            current = self._conn.execute(
                'SELECT status FROM proposals WHERE id = %s AND "user" = %s FOR UPDATE',
                (proposal_id, user),
            ).fetchone()
            if current is None:
                raise ProposalNotFound("Proposal not found.")
            check_transition(current[0], new_status)
            row = self._conn.execute(
                "UPDATE proposals SET status = %s, issue_url = %s, issue_number = %s, error = %s, "
                f"updated_at = now() WHERE id = %s RETURNING {_COLUMNS}",
                (
                    new_status,
                    result.issue_url if result else None,
                    result.issue_number if result else None,
                    error,
                    proposal_id,
                ),
            ).fetchone()
        if row is None:
            raise ProposalNotFound("Proposal not found.")
        return _record(row)

    @contextmanager
    def _transaction(self) -> Iterator[None]:
        try:
            yield
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise


def _record(row: tuple[Any, ...]) -> StoredProposal:
    proposal_id, user, proposal, status, issue_url, issue_number, error = row
    result = (
        IssueResult(issue_url=issue_url, issue_number=issue_number)
        if issue_url is not None and issue_number is not None
        else None
    )
    return StoredProposal(
        id=proposal_id,
        user=user,
        proposal=ActionProposal.model_validate(proposal),
        status=status,
        result=result,
        error=error,
    )
