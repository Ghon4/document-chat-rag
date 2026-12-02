"""The allow-check: the one place that decides what the agent may propose.

It runs in code, after the model has answered, so nothing the model writes or
reads can widen it. A draft passes only if the action is the single allowed one
and the repo is exactly the configured one. Anything else raises PolicyViolation
and never becomes a proposal.
"""

import logging

from python_ai.schemas import ActionName, ActionProposal, ProposalDraft

logger = logging.getLogger(__name__)

ALLOWED_ACTION: ActionName = "create_github_issue"


class PolicyViolation(Exception):
    """The model proposed something outside the allowed action or repo.

    The message is fixed text written for the client. It never repeats what the
    model proposed.
    """


def check_proposal(draft: ProposalDraft, allowed_repo: str) -> ActionProposal:
    """Return the draft as a checked proposal, or raise PolicyViolation."""
    if draft.action != ALLOWED_ACTION:
        logger.warning("proposal refused: action is not allowed")
        raise PolicyViolation("The proposed action is not allowed.")
    if draft.repo != allowed_repo:
        logger.warning("proposal refused: repo is not the configured one")
        raise PolicyViolation("The proposed repo is not the configured repository.")
    return ActionProposal(
        action=ALLOWED_ACTION,
        repo=allowed_repo,
        title=draft.title,
        body=draft.body,
        rationale=draft.rationale,
    )
