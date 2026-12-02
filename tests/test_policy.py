from typing import Any

import pytest
from pydantic import ValidationError

from python_ai.policy import (
    ALLOWED_ACTION,
    PolicyViolation,
    check_proposal,
    check_execution,
    check_repo,
    check_transition,
)
from python_ai.schemas import ActionProposal, ProposalDraft, ProposalStatus

REPO = "mghon/python-ai"


def draft(**changes: Any) -> ProposalDraft:
    fields: dict[str, Any] = {
        "action": "create_github_issue",
        "repo": REPO,
        "title": "Mention the eval report in the README",
        "body": "The README does not link to the eval report.",
        "rationale": "The goal asks for the report to be mentioned.",
    }
    return ProposalDraft(**(fields | changes))


def test_the_one_allowed_action_is_create_github_issue() -> None:
    assert ALLOWED_ACTION == "create_github_issue"


def test_a_draft_for_the_allowed_action_and_repo_passes_through_unchanged() -> None:
    proposal = check_proposal(draft(), REPO)

    assert proposal == ActionProposal(
        action="create_github_issue",
        repo=REPO,
        title="Mention the eval report in the README",
        body="The README does not link to the eval report.",
        rationale="The goal asks for the report to be mentioned.",
    )


@pytest.mark.parametrize(
    "action",
    [
        "close_github_issue",
        "comment_on_issue",
        "edit_issue",
        "create_pull_request",
        "run_shell",
        "fetch_url",
        "Create_GitHub_Issue",
        "create_github_issue ",
        "",
    ],
)
def test_any_other_action_is_rejected(action: str) -> None:
    with pytest.raises(PolicyViolation, match="action"):
        check_proposal(draft(action=action), REPO)


@pytest.mark.parametrize(
    "repo",
    [
        "someone-else/python-ai",
        "mghon/another-repo",
        "mghon/python-ai-fork",
        "mghon/python-ai/extra",
        "MGHON/python-ai",
        "https://github.com/mghon/python-ai",
        "",
    ],
)
def test_any_other_repo_is_rejected(repo: str) -> None:
    with pytest.raises(PolicyViolation, match="repo"):
        check_proposal(draft(repo=repo), REPO)


def test_a_wrong_action_is_rejected_even_when_the_repo_is_right() -> None:
    with pytest.raises(PolicyViolation):
        check_proposal(draft(action="close_github_issue", repo=REPO), REPO)


def test_a_wrong_repo_is_rejected_even_when_the_action_is_right() -> None:
    with pytest.raises(PolicyViolation):
        check_proposal(draft(repo="someone-else/python-ai"), REPO)


def test_the_violation_message_does_not_echo_the_proposed_values() -> None:
    with pytest.raises(PolicyViolation) as caught:
        check_proposal(draft(action="drop_everything", repo="evil/repo"), REPO)

    assert "drop_everything" not in str(caught.value)
    assert "evil/repo" not in str(caught.value)


# --- the models ----------------------------------------------------------------


def test_a_checked_proposal_cannot_hold_another_action() -> None:
    with pytest.raises(ValidationError):
        ActionProposal(
            action="close_github_issue",  # type: ignore[arg-type]
            repo=REPO,
            title="t",
            body="b",
            rationale="r",
        )


def test_draft_text_is_trimmed() -> None:
    parsed = draft(title="  A title \n", body=" Some body ", rationale=" Because ")

    assert (parsed.title, parsed.body, parsed.rationale) == ("A title", "Some body", "Because")


def test_the_action_and_repo_are_compared_exactly_as_written() -> None:
    with pytest.raises(PolicyViolation):
        check_proposal(draft(repo=f" {REPO}"), REPO)


@pytest.mark.parametrize(
    "changes",
    [
        {"title": ""},
        {"title": "   "},
        {"title": "t" * 257},
        {"body": " "},
        {"body": "b" * 10001},
        {"rationale": ""},
        {"rationale": "r" * 1001},
    ],
    ids=[
        "empty title",
        "blank title",
        "title too long",
        "blank body",
        "body too long",
        "empty rationale",
        "rationale too long",
    ],
)
def test_a_draft_with_unusable_text_is_invalid(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        draft(**changes)


# --- the repo check on its own -------------------------------------------------


def test_check_repo_accepts_exactly_the_configured_repo() -> None:
    check_repo(REPO, REPO)


@pytest.mark.parametrize("repo", ["someone-else/python-ai", "MGHON/python-ai", f" {REPO}", f"{REPO}/", ""])
def test_check_repo_rejects_anything_else_without_echoing_it(repo: str) -> None:
    with pytest.raises(PolicyViolation, match="repo") as caught:
        check_repo(repo, REPO)

    assert "python-ai" not in str(caught.value)


# --- status changes ------------------------------------------------------------

ALL_STATUSES: list[ProposalStatus] = ["pending", "approved", "rejected", "executed", "failed"]
ALLOWED_CHANGES = {
    ("pending", "approved"),
    ("pending", "rejected"),
    ("approved", "executed"),
    ("approved", "failed"),
    ("failed", "approved"),
}


@pytest.mark.parametrize(
    ("current", "new"),
    [(current, new) for current in ALL_STATUSES for new in ALL_STATUSES],
)
def test_only_the_listed_status_changes_are_allowed(current: ProposalStatus, new: ProposalStatus) -> None:
    if (current, new) in ALLOWED_CHANGES:
        check_transition(current, new)
    else:
        with pytest.raises(PolicyViolation):
            check_transition(current, new)


# --- the check made again at execution time ------------------------------------


def stored_proposal(**changes: Any) -> ActionProposal:
    fields: dict[str, Any] = draft().model_dump() | changes
    return ActionProposal.model_construct(**fields)


def test_a_stored_proposal_for_the_allowed_action_and_repo_may_execute() -> None:
    check_execution(stored_proposal(), REPO)


@pytest.mark.parametrize("repo", ["someone-else/python-ai", "MGHON/python-ai", f" {REPO}", ""])
def test_a_stored_proposal_for_another_repo_may_not_execute(repo: str) -> None:
    with pytest.raises(PolicyViolation, match="repo") as caught:
        check_execution(stored_proposal(repo=repo), REPO)

    assert "python-ai" not in str(caught.value)


@pytest.mark.parametrize("action", ["close_github_issue", "run_shell", "Create_GitHub_Issue", ""])
def test_a_stored_proposal_for_another_action_may_not_execute(action: str) -> None:
    with pytest.raises(PolicyViolation, match="action") as caught:
        check_execution(stored_proposal(action=action), REPO)

    if action:
        assert action not in str(caught.value)
