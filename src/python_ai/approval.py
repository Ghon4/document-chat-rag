"""Approving, rejecting and recording proposals.

This is the only place a stored proposal can turn into a GitHub issue, and it
happens only through execute_proposal, which a person triggers by approving in
the app. The steps, in this order:

1. Find the user's proposal. Another user's id looks like an unknown one.
2. If it is already executed, return the stored result. Nothing is sent, so
   approving twice never creates a second issue.
3. Run the allow-check again on the stored proposal. A row that is not the one
   allowed action in the configured repo is refused here, whatever its status.
4. Claim it: pending (or failed) -> approved. The store makes this change
   atomically, so of two simultaneous approvals only one gets past this line.
5. Make the one GitHub call.
6. Record executed with the issue, or failed with a fixed message.

Every path writes one audit row.
"""

import logging
from typing import Any

from python_ai.audit import AuditLog
from python_ai.github_client import GitHubError, IssueCreator
from python_ai.policy import PolicyViolation, check_execution
from python_ai.proposals import ProposalStore, StoredProposal
from python_ai.schemas import ActionProposal, ProposalStatus

logger = logging.getLogger(__name__)

EXECUTION_FAILED_MESSAGE = "The issue could not be created."


class ProposalConflict(Exception):
    """The proposal is not in a state that allows this. The message is fixed text."""


class ExecutionFailed(Exception):
    """The GitHub call did not create an issue. The message is fixed text."""


def proposal_snapshot(record: StoredProposal) -> dict[str, Any]:
    """A stored proposal as the audit log keeps it: its id and what it says."""
    return {"id": record.id, **record.proposal.model_dump()}


def record_proposal(user: str, proposal: ActionProposal, *, store: ProposalStore, audit: AuditLog) -> StoredProposal:
    """Keep a checked proposal for approval and log that it was proposed."""
    record = store.add(user, proposal)
    audit.record(user, "proposed", proposal=proposal_snapshot(record))
    return record


def record_refusal(user: str, message: str, *, audit: AuditLog) -> None:
    """Log that the allow-check turned a draft away. The message is the fixed one it gave."""
    audit.record(user, "refused", error=message)


def execute_proposal(
    user: str,
    proposal_id: str,
    *,
    repo: str,
    store: ProposalStore,
    audit: AuditLog,
    github: IssueCreator,
) -> StoredProposal:
    """Approve the proposal and create its issue, once.

    Raises ProposalNotFound, PolicyViolation (not the allowed action or repo),
    ProposalConflict (rejected, or another request is already executing it) and
    ExecutionFailed (the GitHub call did not work; the proposal can be approved
    again).
    """
    record = store.get(user, proposal_id)
    if record.status == "executed":
        return record

    try:
        check_execution(record.proposal, repo)
    except PolicyViolation as exc:
        audit.record(user, "refused", proposal=proposal_snapshot(record), error=str(exc))
        raise

    try:
        store.transition(user, proposal_id, "approved")
    except PolicyViolation:
        latest = store.get(user, proposal_id)
        if latest.status == "executed":
            # Another request finished while this one was waiting. Same answer as a repeat.
            return latest
        raise ProposalConflict(_conflict_message(latest.status)) from None

    proposal = record.proposal
    try:
        issue = github.create_issue(proposal.repo, proposal.title, proposal.body)
    except Exception as exc:
        message = str(exc) if isinstance(exc, GitHubError) else EXECUTION_FAILED_MESSAGE
        # Only the type is logged: the text of an unexpected error is not ours to trust.
        logger.warning("execution failed: %s", type(exc).__name__)
        store.transition(user, proposal_id, "failed", error=message)
        audit.record(user, "failed", proposal=proposal_snapshot(record), error=message)
        raise ExecutionFailed(message) from None

    try:
        done = store.transition(user, proposal_id, "executed", result=issue)
        audit.record(user, "executed", proposal=proposal_snapshot(done), result=issue.model_dump())
    except Exception:
        # The issue exists but the record of it was not saved. Say where it is.
        logger.error("issue %s was created but could not be recorded", issue.issue_url)
        raise
    return done


def reject_proposal(user: str, proposal_id: str, *, store: ProposalStore, audit: AuditLog) -> StoredProposal:
    """Record a person's no. Nothing is sent. Only a pending proposal can be rejected."""
    try:
        record = store.transition(user, proposal_id, "rejected")
    except PolicyViolation:
        latest = store.get(user, proposal_id)
        raise ProposalConflict(_conflict_message(latest.status)) from None
    audit.record(user, "rejected", proposal=proposal_snapshot(record))
    return record


def _conflict_message(status: ProposalStatus) -> str:
    messages: dict[ProposalStatus, str] = {
        "rejected": "This proposal was rejected.",
        "approved": "This proposal is already being executed.",
        "executed": "This proposal was already executed.",
        "failed": "This proposal failed. Approve it again to retry.",
        "pending": "This proposal cannot be changed right now.",
    }
    return messages[status]
