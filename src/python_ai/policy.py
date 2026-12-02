"""The allow-check: the one place that decides what the agent may do.

It runs in code, after the model has answered, so nothing the model writes or
reads can widen it. A draft passes only if the action is the single allowed one
and the repo is exactly the configured one, and its text holds nothing a person
cannot see. A stored proposal can only move
forward through its statuses, one step at a time. The same action and repo check
runs again when a stored proposal is about to execute, so a row that never
passed the first check still cannot send anything. Anything else raises
PolicyViolation and never takes effect.
"""

import logging
import re

from python_ai.schemas import ActionName, ActionProposal, ProposalDraft, ProposalStatus

logger = logging.getLogger(__name__)

ALLOWED_ACTION: ActionName = "create_github_issue"

# Characters a person cannot see in the approval screen but that still reach
# GitHub: control characters (other than tab and line breaks), soft hyphen, zero
# width and invisible operator characters, byte order mark, bidirectional
# overrides, embeddings and isolates, and the "tag" block used to hide text.
# The plain left-to-right and right-to-left marks and the zero-width joiners
# stay allowed, because ordinary Arabic and Persian text needs them.
_HIDDEN_TEXT = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u00ad\u200b\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff"
    r"\U000e0000-\U000e007f]"
)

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


def check_visible(*texts: str) -> None:
    """Raise PolicyViolation if any text holds characters a person cannot see."""
    if any(_HIDDEN_TEXT.search(text) for text in texts):
        logger.warning("proposal refused: it holds hidden text")
        raise PolicyViolation("The proposal contains hidden text.")


def check_proposal(draft: ProposalDraft, allowed_repo: str) -> ActionProposal:
    """Return the draft as a checked proposal, or raise PolicyViolation."""
    if draft.action != ALLOWED_ACTION:
        logger.warning("proposal refused: action is not allowed")
        raise PolicyViolation("The proposed action is not allowed.")
    check_repo(draft.repo, allowed_repo)
    check_visible(draft.title, draft.body, draft.rationale)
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
    check_visible(proposal.title, proposal.body, proposal.rationale)


def check_transition(current: ProposalStatus, new: ProposalStatus) -> None:
    """Raise PolicyViolation unless a proposal may move from current to new."""
    if (current, new) not in _ALLOWED_TRANSITIONS:
        logger.warning("status change refused: %s to %s", current, new)
        raise PolicyViolation("That status change is not allowed.")
