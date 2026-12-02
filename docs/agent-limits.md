# Agent limits

The agent does one thing: it can propose a new issue in one GitHub repository that I own. It never acts on its own. A person approves each issue before anything is created.

The agent only proposes. An issue is created in one place only: `POST /agent/execute`, which runs when a person taps Approve in the app. Everything below describes the limits that apply on the way there.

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

The same check also refuses a title, body or rationale that holds text a person cannot see in the approval screen: control characters, zero-width and other invisible characters, bidirectional overrides and the Unicode tag block. What the person reads is then what GitHub receives. The check runs again at execute time. The cases that test all of this are in `docs/injection-tests.md`.

The agent runs as a small loop in `src/python_ai/agent.py`. The model asks for one of two tools each turn, and the loop runs it and records what came back in a trace that `POST /agent/propose` returns with the proposal:

- `search_docs` reads the requesting user's own chunks.
- `create_github_issue` is staged only. It builds the exact API call (method, path, JSON body) and returns it as text. Nothing is sent, and no code in the agent can send it.

A run is cut off after `MAX_AGENT_STEPS` turns (6) and fails with a 502 instead of continuing. Tool arguments are validated before a tool runs, and the allow-check above runs again on the final proposal, so a run that ends out of bounds is refused with a 403.

If `GITHUB_REPO` is missing or is not in `owner/name` form, settings read it as unset, so `POST /agent/propose` returns 503 with the detail `GITHUB_REPO is not set. Add it to .env.` and nothing runs.

## The LangGraph version and the MCP server

`POST /agent/propose` now runs on a LangGraph graph by default (`src/python_ai/agent_graph.py`). The hand-written loop in `src/python_ai/agent.py` is still there. Set `AGENT_ENGINE=loop` to use it; any other value means the graph. Both give the same response, the same trace, the same prompt, the same step limit and the same allow-check, and a test runs one script through both to prove it.

**What the graph gave over the hand-written loop.** The loop's flow lives in a `for` statement and a few `if`s, so the only way to see it is to read the code. The graph writes the flow down as data: three nodes (plan, tool, finalize), a typed state, and two choices between nodes, each a small function of the state. The step limit is one of those choices, so the model cannot talk its way past it. Because the shape is explicit, it can be drawn, tested node by node, and extended later, for example with a pause that waits for a person, without rewriting a loop. For this step it adds no power. It is the same behaviour in a structure that is easier to inspect and grow.

**What MCP is for.** MCP (Model Context Protocol) is a standard way for one program to list and call tools that live in another program. Here the tools run in a small local server (`src/python_ai/mcp_server.py`) that the API starts as a child process and talks to over stdin and stdout. The graph does not call the tools directly. It asks the server what tools it has and calls them by name. That puts the tools behind a clear boundary: the server is fixed to one user and one repo when it starts, so no tool takes a user from the model, and it gets only the few settings it needs, not the API's whole environment. The same two tools could later be used by any other MCP client without being rewritten. The server is local only, and it offers the same two tools as before: `search_docs` reads, and `create_github_issue` stages and never sends.

Nothing here adds a way to act. The server has no GitHub client and no token, and the allow-check still runs on the graph's final proposal. The MCP tool still only stages.

## Approval and execution

A proposal that passes the allow-check is stored (the `proposals` table) as `pending`, with an id, and the app lists it. Nothing is sent to GitHub until a person acts on it.

- **Approve** is `POST /agent/execute` with the proposal id. It makes exactly one request, `POST https://api.github.com/repos/{GITHUB_REPO}/issues`, with the title and body that were stored, and records the issue's URL and number. Approving the same id again returns the stored result and sends nothing, so one proposal can never create two issues.
- **Reject** is `POST /agent/reject`. It records the decision and sends nothing. A rejected proposal can never be executed.
- There is no other route, flag or request field that executes. Unknown fields in the request are refused.

The checks, in order, when execute runs: the proposal must belong to the requesting user (another user's id answers like an unknown one); `check_execution` in `policy.py` asks again that it is the one allowed action in the configured repo, so a row that never passed the first check is refused with a 403 and nothing is sent; then the proposal moves from `pending` to `approved` in one atomic step, so two simultaneous approvals cannot both send; then the one call is made. The GitHub client (`src/python_ai/github_client.py`) checks the repo a third time and can only reach the create-issue endpoint of the repo it was built with.

If the call fails, the proposal becomes `failed` with a fixed message, and a person can approve it again. The client never retries by itself, because a lost answer could hide a created issue. A proposal stuck as `approved` (the process died mid-call) is not executed again automatically: check the repository first.

### The token

`GITHUB_TOKEN` is a fine-grained personal access token limited to the one repository, with only Issues: Read and write. It is read from the environment by the GitHub client and nowhere else. It is not in the repr of the settings or the client, it is not passed to the tool server, and it is never logged. Error messages are fixed text chosen from the status code: they never include the token, the response body or the exception text. The only things kept from a success are the issue's URL and number.

### The audit log

Every decision writes one row to `audit_log` (id, ts, user, proposal, decision, result, error), and rows are only ever added: `proposed` (stored for approval), `executed` (approved and the issue exists), `rejected`, `failed` (approved and the call did not work) and `refused` (the allow-check turned something away, at propose or at execute). A repeat approval of an executed proposal is a read, not a decision, so it writes nothing.