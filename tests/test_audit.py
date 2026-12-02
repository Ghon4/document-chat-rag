from datetime import timedelta

import pytest
from pydantic import ValidationError

from python_ai.audit import AuditEntry, InMemoryAuditLog
from python_ai.approval import proposal_snapshot
from python_ai.proposals import InMemoryProposalStore
from python_ai.schemas import ActionProposal

REPO = "mghon/python-ai"


def proposal() -> ActionProposal:
    return ActionProposal(
        action="create_github_issue",
        repo=REPO,
        title="Mention the eval report",
        body="The README does not link to the eval report.",
        rationale="The goal asks for the report to be mentioned.",
    )


def test_a_recorded_entry_has_an_id_a_utc_time_and_what_was_given() -> None:
    log = InMemoryAuditLog()

    entry = log.record("alice", "proposed", proposal={"id": "p1"})

    assert entry.id == 1
    assert entry.ts.utcoffset() == timedelta(0)
    assert (entry.user, entry.decision, entry.proposal) == ("alice", "proposed", {"id": "p1"})
    assert entry.result is None
    assert entry.error is None


def test_entries_are_kept_in_order_and_per_user() -> None:
    log = InMemoryAuditLog()
    log.record("alice", "proposed")
    log.record("bob", "refused", error="No.")
    log.record("alice", "rejected")

    assert [entry.decision for entry in log.list_for("alice")] == ["proposed", "rejected"]
    assert [entry.decision for entry in log.list_for("bob")] == ["refused"]
    assert log.list_for("carol") == []
    assert [entry.id for entry in log.list_for("alice")] == [1, 3]


@pytest.mark.parametrize("decision", ["proposed", "executed", "rejected", "failed", "refused"])
def test_every_known_decision_can_be_recorded(decision: str) -> None:
    assert InMemoryAuditLog().record("alice", decision).decision == decision  # type: ignore[arg-type]


def test_an_unknown_decision_is_not_recorded() -> None:
    log = InMemoryAuditLog()

    with pytest.raises(ValidationError):
        log.record("alice", "approved-ish")  # type: ignore[arg-type]

    assert log.list_for("alice") == []


def test_an_entry_cannot_be_edited_and_the_log_keeps_its_own_copy() -> None:
    log = InMemoryAuditLog()
    given = {"id": "p1"}
    entry = log.record("alice", "proposed", proposal=given)

    given["id"] = "changed"

    with pytest.raises(ValidationError):
        entry.decision = "executed"  # type: ignore[misc]
    assert log.list_for("alice")[0].proposal == {"id": "p1"}
    assert isinstance(entry, AuditEntry)


def test_the_snapshot_of_a_stored_proposal_carries_its_id_and_text() -> None:
    saved = InMemoryProposalStore().add("alice", proposal())

    snapshot = proposal_snapshot(saved)

    assert snapshot == {"id": saved.id, **proposal().model_dump()}
