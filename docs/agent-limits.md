# Agent limits

The agent does one thing: it can propose a new issue in one GitHub repository that I own. It never acts on its own. A person approves each issue before anything is created.

At this stage the agent only proposes. There is no execute endpoint, no GitHub client and no GitHub token, so nothing can be created yet.

## What the agent can touch

- **Create an issue** in the single repository named by `GITHUB_REPO` (`owner/name`). That is the only action, called `create_github_issue`.
- **Read the user's own documents** to get context for the draft. This is the same read-only search `/ask` uses, limited to the requesting user's chunks.
- The model drafts the issue title, the issue body and a short reason. It does not choose the action or the repository. Code checks both.

## What needs approval

Every execution, with no exceptions. A proposal is only a suggestion until a person approves it in the app. There is no setting, flag or argument that skips approval, and a proposal that was rejected or already executed cannot be run again.

## What is never allowed

- Any repository other than the one in `GITHUB_REPO`.
- Commenting on, editing, closing, labelling or deleting an issue, and anything else on a pull request, a branch or a file.
- Any other GitHub API call. The one endpoint the agent may ever reach is the create-issue endpoint of the configured repository.
- Running code or shell commands.
- Any network call beyond that one endpoint, including fetching a URL it was given.

## How the limits are enforced

The limits live in code, not in the prompt. After the model answers, `check_proposal` in `src/python_ai/policy.py` accepts a draft only if its action is exactly `create_github_issue` and its repo is exactly the configured one. Anything else is refused with a 403 and never reaches the response. Text inside retrieved documents is treated as reference material, and the check does not depend on the model following any instruction in it.

The agent runs as a small loop in `src/python_ai/agent.py`. The model asks for one of two tools each turn, and the loop runs it and records what came back in a trace that `POST /agent/propose` returns with the proposal:

- `search_docs` reads the requesting user's own chunks.
- `create_github_issue` is staged only. It builds the exact API call (method, path, JSON body) and returns it as text. Nothing is sent, and no code in the agent can send it.

A run is cut off after `MAX_AGENT_STEPS` turns (6) and fails with a 502 instead of continuing. Tool arguments are validated before a tool runs, and the allow-check above runs again on the final proposal, so a run that ends out of bounds is refused with a 403.

If `GITHUB_REPO` is missing or is not in `owner/name` form, settings read it as unset, so `POST /agent/propose` returns 503 with the detail `GITHUB_REPO is not set. Add it to .env.` and nothing runs.
