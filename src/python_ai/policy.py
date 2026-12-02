"""The allow-check: the one place that decides what the agent may do.

It runs in code, after the model has answered, so nothing the model writes or
reads can widen it. A draft passes only if the action is the single allowed one
and the repo is exactly the configured one. A stored proposal can only move
forward through its statuses, one step at a time. The same action and repo check
runs again when a stored proposal is about to execute, so a row that never
passed the first check still cannot send anything. Anything else raises
PolicyViolation and never takes effect.
"""

import logging

from python_ai.schemas import ActionName, ActionProposal, ProposalDraft, ProposalStatus

logger = logging.getLogger(__name__)

ALLOWED_ACTION: ActionName = "create_github_issue"

# There is no way to skip approval: only an approved proposal can be executed or
# marked failed. The one way back is failed -> approved, which is a person
# approving again after a failed attempt. A rejected or executed proposal is final.
_ALLOWED_TRANSITIONS: frozenset[tuple[ProposalStatus, ProposalStatus]] = frozenset(
    {
        ("pending", "approved"),
        ("pending", "rejected"),
        ("approved", "executed"),
        ("approved", "failed"),
        ("failed", "approved"),
    }
)


class PolicyViolation(Exception):
    """Something outside the allowed action, repo or status change was attempted.

    The message is fixed text written for the client. It never repeats what the
    model proposed.
    """


def check_repo(repo: str, allowed_repo: str) -> None:
    """Raise PolicyViolation unless the repo is exactly the configured one."""
    if repo != allowed_repo:
        logger.warning("proposal refused: repo is not the configured one")
        raise PolicyViolation("The proposed repo is not the configured repository.")


def check_proposal(draft: ProposalDraft, allowed_repo: str) -> ActionProposal:
    """Return the draft as a checked proposal, or raise PolicyViolation."""
    if draft.action != ALLOWED_ACTION:
        logger.warning("proposal refused: action is not allowed")
        raise PolicyViolation("The proposed action is not allowed.")
    check_repo(draft.repo, allowed_repo)
    return ActionProposal(
        action=ALLOWED_ACTION,
        repo=allowed_repo,
        title=draft.title,
        body=draft.body,
        rationale=draft.rationale,
    )


def check_execution(proposal: ActionProposal, allowed_repo: str) -> None:
    """Raise PolicyViolation unless a stored proposal is still the one allowed action.

    A stored proposal normally passed check_proposal already. This asks again at
    the last moment, so a row that was changed or written another way cannot send
    anything.
    """
    if proposal.action != ALLOWED_ACTION:
        logger.warning("execution refused: action is not allowed")
        raise PolicyViolation("The proposed action is not allowed.")
    check_repo(proposal.repo, allowed_repo)


def check_transition(current: ProposalStatus, new: ProposalStatus) -> None:
    """Raise PolicyViolation unless a proposal may move from current to new."""
    if (current, new) not in _ALLOWED_TRANSITIONS:
        logger.warning("status change refused: %s to %s", current, new)
        raise PolicyViolation("That status change is not allowed.")
