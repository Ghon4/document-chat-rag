"""Where checked proposals are kept, per user, with a one-way status.

This only records state. Nothing here sends anything anywhere: moving a proposal
to "executed" is bookkeeping, and the rules for which moves are allowed live in
policy.py. A proposal that belongs to someone else is reported exactly like one
that does not exist, so ids cannot be probed.
"""

import threading
import uuid
from typing import Protocol

from pydantic import BaseModel, ConfigDict

from python_ai.policy import check_transition
from python_ai.schemas import ActionProposal, ProposalStatus


class StoredProposal(BaseModel):
    """A proposal as stored: who owns it and where it stands. Read-only."""

    model_config = ConfigDict(frozen=True)

    id: str
    user: str
    proposal: ActionProposal
    status: ProposalStatus


class ProposalNotFound(Exception):
    """No proposal with that id belongs to that user."""


class ProposalStore(Protocol):
    def add(self, user: str, proposal: ActionProposal) -> StoredProposal:
        """Keep a new pending proposal for the user."""

    def get(self, user: str, proposal_id: str) -> StoredProposal:
        """The user's proposal, or ProposalNotFound."""

    def list_for(self, user: str) -> list[StoredProposal]:
        """The user's own proposals, oldest first."""

    def transition(self, user: str, proposal_id: str, new_status: ProposalStatus) -> StoredProposal:
        """Move the user's proposal to a new status, or raise.

        ProposalNotFound if it is not theirs, PolicyViolation if the move is not
        an allowed forward step.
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

    def transition(self, user: str, proposal_id: str, new_status: ProposalStatus) -> StoredProposal:
        with self._lock:
            record = self._owned(user, proposal_id)
            check_transition(record.status, new_status)
            updated = record.model_copy(update={"status": new_status})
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
