import pytest
from pydantic import ValidationError

from python_ai.policy import PolicyViolation
from python_ai.proposals import InMemoryProposalStore, ProposalNotFound, ProposalStore
from python_ai.schemas import ActionProposal, IssueResult, ProposalStatus

REPO = "mghon/python-ai"


def proposal(title: str = "Mention the eval report") -> ActionProposal:
    return ActionProposal(
        action="create_github_issue",
        repo=REPO,
        title=title,
        body="The README does not link to the eval report.",
        rationale="The goal asks for the report to be mentioned.",
    )


def store() -> ProposalStore:
    return InMemoryProposalStore()


# --- adding and reading --------------------------------------------------------


def test_a_new_proposal_is_pending_and_owned_by_its_user() -> None:
    saved = store().add("alice", proposal())

    assert saved.status == "pending"
    assert saved.user == "alice"
    assert saved.proposal == proposal()
    assert saved.id


def test_every_proposal_gets_its_own_hard_to_guess_id() -> None:
    proposals = store()

    ids = {proposals.add("alice", proposal()).id for _ in range(100)}

    assert len(ids) == 100
    assert all(len(proposal_id) == 32 for proposal_id in ids)


def test_the_owner_can_read_a_proposal_back() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    assert proposals.get("alice", saved.id) == saved


def test_the_store_keeps_its_own_copy_of_the_proposal() -> None:
    proposals = store()
    original = proposal()
    saved = proposals.add("alice", original)

    original.title = "Changed afterwards"

    assert proposals.get("alice", saved.id).proposal.title == "Mention the eval report"


def test_a_stored_record_cannot_be_edited_in_place() -> None:
    saved = store().add("alice", proposal())

    with pytest.raises(ValidationError):
        saved.status = "executed"  # type: ignore[misc]


# --- per-user isolation --------------------------------------------------------


def test_another_user_cannot_read_the_proposal() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    with pytest.raises(ProposalNotFound):
        proposals.get("bob", saved.id)


def test_another_users_id_looks_exactly_like_an_unknown_id() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    with pytest.raises(ProposalNotFound) as other:
        proposals.get("bob", saved.id)
    with pytest.raises(ProposalNotFound) as unknown:
        proposals.get("bob", "0" * 32)

    assert str(other.value) == str(unknown.value)


def test_a_list_holds_only_the_users_own_proposals_oldest_first() -> None:
    proposals = store()
    first = proposals.add("alice", proposal("First"))
    proposals.add("bob", proposal("Bobs"))
    second = proposals.add("alice", proposal("Second"))

    assert proposals.list_for("alice") == [first, second]
    assert [saved.proposal.title for saved in proposals.list_for("bob")] == ["Bobs"]
    assert proposals.list_for("carol") == []


@pytest.mark.parametrize("new_status", ["approved", "rejected", "executed"])
def test_another_user_cannot_change_the_status(new_status: ProposalStatus) -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    with pytest.raises(ProposalNotFound):
        proposals.transition("bob", saved.id, new_status)

    assert proposals.get("alice", saved.id).status == "pending"


# --- one-time state transitions ------------------------------------------------


def test_a_proposal_can_be_approved_and_then_executed() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    approved = proposals.transition("alice", saved.id, "approved")
    executed = proposals.transition("alice", saved.id, "executed")

    assert approved.status == "approved"
    assert executed.status == "executed"
    assert proposals.get("alice", saved.id).status == "executed"


def test_a_proposal_can_be_rejected() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    assert proposals.transition("alice", saved.id, "rejected").status == "rejected"


def test_a_transition_keeps_everything_but_the_status() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    approved = proposals.transition("alice", saved.id, "approved")

    assert approved.model_copy(update={"status": "pending"}) == saved


def test_a_pending_proposal_cannot_skip_approval() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    with pytest.raises(PolicyViolation):
        proposals.transition("alice", saved.id, "executed")

    assert proposals.get("alice", saved.id).status == "pending"


# --- results, errors and the retry path ----------------------------------------

ISSUE = IssueResult(issue_url="https://github.com/mghon/python-ai/issues/9", issue_number=9)


def test_a_new_proposal_has_no_result_and_no_error() -> None:
    saved = store().add("alice", proposal())

    assert saved.result is None
    assert saved.error is None


def test_the_result_is_kept_with_the_executed_status() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())
    proposals.transition("alice", saved.id, "approved")

    executed = proposals.transition("alice", saved.id, "executed", result=ISSUE)

    assert executed.result == ISSUE
    assert proposals.get("alice", saved.id).result == ISSUE


def test_a_failure_is_kept_with_its_message_and_a_retry_clears_it() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())
    proposals.transition("alice", saved.id, "approved")

    failed = proposals.transition("alice", saved.id, "failed", error="GitHub did not answer in time.")
    retried = proposals.transition("alice", saved.id, "approved")
    executed = proposals.transition("alice", saved.id, "executed", result=ISSUE)

    assert (failed.status, failed.error) == ("failed", "GitHub did not answer in time.")
    assert (retried.status, retried.error) == ("approved", None)
    assert (executed.status, executed.error, executed.result) == ("executed", None, ISSUE)


def test_an_executed_proposal_cannot_fail_or_be_retried() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())
    proposals.transition("alice", saved.id, "approved")
    proposals.transition("alice", saved.id, "executed", result=ISSUE)

    for new_status in ("failed", "approved"):
        with pytest.raises(PolicyViolation):
            proposals.transition("alice", saved.id, new_status)  # type: ignore[arg-type]

    assert proposals.get("alice", saved.id).result == ISSUE


def test_a_pending_proposal_cannot_be_marked_failed() -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())

    with pytest.raises(PolicyViolation):
        proposals.transition("alice", saved.id, "failed", error="x")


@pytest.mark.parametrize(
    ("path", "new_status"),
    [
        (["approved"], "approved"),
        (["approved"], "pending"),
        (["approved"], "rejected"),
        (["approved", "executed"], "executed"),
        (["approved", "executed"], "approved"),
        (["approved", "executed"], "rejected"),
        (["rejected"], "approved"),
        (["rejected"], "executed"),
        (["rejected"], "rejected"),
    ],
    ids=[
        "approve twice",
        "approved back to pending",
        "approved then rejected",
        "execute twice",
        "executed then approved",
        "executed then rejected",
        "approve a rejected one",
        "execute a rejected one",
        "reject twice",
    ],
)
def test_a_state_change_happens_only_once_and_only_forward(
    path: list[ProposalStatus],
    new_status: ProposalStatus,
) -> None:
    proposals = store()
    saved = proposals.add("alice", proposal())
    for step in path:
        proposals.transition("alice", saved.id, step)
    before = proposals.get("alice", saved.id)

    with pytest.raises(PolicyViolation):
        proposals.transition("alice", saved.id, new_status)

    assert proposals.get("alice", saved.id) == before


def test_a_transition_on_an_unknown_id_is_not_found() -> None:
    with pytest.raises(ProposalNotFound):
        store().transition("alice", "0" * 32, "approved")
