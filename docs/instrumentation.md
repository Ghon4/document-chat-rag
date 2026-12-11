# Tracing the agent with Sentry

The API sends agent traces to Sentry: one trace per `POST /agent/propose`, with
the model calls, the tool calls and what each one cost. It is off unless
`SENTRY_DSN` is set, so a test run or a deploy without a DSN behaves exactly as
before, and the default test suite still touches no network.

## What one trace contains

| Span | Op | What it holds |
| --- | --- | --- |
| `POST /agent/propose` | `http.server` | the request, from FastAPI |
| `invoke_agent LangGraph` | `gen_ai.invoke_agent` | the graph run, from the LangGraph integration |
| `chat gemini-3.5-flash-lite` | `gen_ai.chat` | one model call: the prompt, the reply, the model, the finish reason and the token counts |
| `execute_tool search_docs` | `gen_ai.execute_tool` | one tool call over MCP: the arguments and what came back |
| `subprocess` | `subprocess` | the tool server child process, from the stdlib integration |

The model call is a sibling of the tool call, not its parent, so the trace shows
model latency and tool latency as separate numbers. Each run also gets its own
conversation id, so the turns of one proposal group together in Sentry's Agents
view.

## Why the model spans are written by hand

Sentry's OpenAI integration reads the OpenAI client. This project talks to
Gemini's OpenAI-compatible endpoint through `httpx`, so no integration can see
the call. `src/python_ai/observability.py` wraps each call in a `gen_ai.chat`
span and sets the attributes Sentry's agent tracing documents, which is what
lets the AI views read token usage and cost without a custom mapping.

## Turning it on

```bash
SENTRY_DSN=https://<key>@o<org>.ingest.sentry.io/<project>
SENTRY_ENVIRONMENT=development   # optional, defaults to development
SENTRY_TRACES_SAMPLE_RATE=1.0    # optional, defaults to every trace
```

Then run the app and post a goal:

```bash
curl -s localhost:8000/agent/propose \
  -H 'content-type: application/json' \
  -d '{"goal": "Add a health check endpoint", "user": "public"}'
```

The spans appear in Sentry under Explore → Agents, and in the project's Traces
view.

## The regression check

`scripts/agent_regression.py` runs a list of goals through `POST /agent/propose`
and exits non-zero if any of them answers 502. It exists because the traces
showed two runs in twenty-one failing that way, on a reply the model could not
read, with nothing to retry it. Run it against the real model and database:

```bash
python scripts/agent_regression.py --limit 20
```
