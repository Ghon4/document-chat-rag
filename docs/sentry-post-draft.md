# One in ten agent runs died on a bad JSON reply. Sentry showed me why.

My document chat has a small agent: you give it a goal, it searches my own documents, and it proposes a GitHub issue. It is Python, FastAPI, LangGraph and a local MCP server, and until this week I had no idea what a run actually cost or where it broke. I only knew that the endpoint sometimes answered 502 and I could not say why.

So I added Sentry agent tracing to it. The first hour of traces found a failure I had been blaming on the model.

## What I built

[document-chat-rag](https://github.com/Ghon4/document-chat-rag) is a document-grounded chat service: FastAPI and pgvector over eight pages of the FastAPI, Pydantic, pytest and uv docs, with a Flutter client. The agent half is bounded on purpose. It gets two tools, `search_docs` and `create_github_issue`, it may take at most six turns, and `create_github_issue` only stages a call: nothing is sent until a person approves it in the app.

I built the chat and the agent earlier this month. The tracing and the fix below are the new work.

## Demo

Live app: [document-chat-rag.pages.dev](https://document-chat-rag.pages.dev/). Open the Actions tab, type a goal, and read the proposal it stages, or the refusal if the goal asks for another repository.

The traces in this post come from the instrumented code running on my machine against the real corpus and the real model (Gemini's free tier through its OpenAI-compatible endpoint). The screenshot below is one of those runs, opened in Sentry.

## How I traced the agent with Sentry

`sentry-sdk` 3.1.0, one DSN in the environment, and tracing stays off when the variable is missing, so the test suite and any deploy without it behave exactly as before.

Three integrations did the easy part: FastAPI and Starlette give me the request, httpx gives me the outbound calls, and LangGraph gives me the graph run and its nodes.

The model calls needed hand work. The provider talks to Gemini through `httpx` directly, not through the OpenAI SDK, so no integration can see the call. Every model request is wrapped in a `gen_ai.chat` span that carries the prompt, the reply, the model, the finish reason and the token counts, using the attribute names Sentry's agent tracing documents:

```python
with observability.chat_span(self._settings.model, message) as span:
    ...
    observability.set_reply(
        span,
        model=completion.model or self._settings.model,
        text=choice.message.content,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
        finish_reason=choice.finish_reason,
    )
```

Tool calls get the same treatment: every MCP call is a `gen_ai.execute_tool` span with the tool name, its arguments and what came back. It is a sibling of the model span, not a child, so model time and tool time never hide inside each other. Each run also sets its own conversation id, which is what groups the turns of one proposal together in the Agents view.

## What the traces showed

### The failure

I ran 21 goals through `/agent/propose`. Two of them came back 502 with "The language model returned an invalid reply", one after 2.5 seconds and one after 4.9.

In the trace, the run looked innocent: one model call, 44 output tokens, no tool call, and then the request was gone. The model call itself was not an error. The model had answered, the reply just was not a JSON object the agent could read, and `parse_turn` raised. Nothing retried, so one bad reply out of the model's day cost the whole run.

That is a bug I could not have found from logs alone, because there was nothing to grep for: the request log said 502, the model log said "ok, 44 tokens".

The fix is one retry, in one place, used by both the graph and the hand-written loop. The second call carries the reply the model actually sent and what was wrong with it:

```python
reply = provider.complete(prompt)
try:
    return parse_turn(reply)
except ProviderError:
    echo = reply[:MAX_RETRY_ECHO_CHARS]
    return parse_turn(provider.complete(prompt + RETRY_NOTE + echo))
```

Then I ran 20 goals again. No 502s, and two of those runs only finished because the retry fired. One of them is the exact goal that failed before the fix:

| | Before | After |
| --- | --- | --- |
| "Speed up the eval run by reusing one database connection" | 502 after 4.85 s, one model call, 44 output tokens | proposal after 4.39 s, three model calls: 287→44, then 372→42, then 1,515→180 |
| 20 runs | 2 failures | 0 failures, 2 recovered by the retry |

### Where the time goes

Across ten runs, 42.4 of the 56.1 seconds spent inside `/agent/propose` were inside model calls. The rest is about 1.4 seconds a run, and the waterfall says what it is: a `subprocess` span of 0.5 to 2.4 seconds starting the MCP tool server as a child process, for a `search_docs` call that itself takes about 240 milliseconds. I have not fixed that yet. It is the next thing on the list, and it is only visible because the tool server has its own span.

### Where the tokens go

The first turn of a run costs 287 input tokens: the rules, the two tool descriptions and the goal. The second turn costs about 1,500 to 1,900, because every turn re-sends the whole prompt plus the document chunks the search returned. The chunks are the point of the product, so I am not cutting them; but now I know that a two-turn run is roughly 85% second turn, and that a run costs Sentry's estimate of about $0.0007 on the free tier.

## Traces and screenshots

The Agents view after a couple of hours of runs: 59 runs, 37 tool calls, $0.0484 estimated. With the Errors filter on, exactly one run is left, the 502 from before the fix.

![Sentry Agents view filtered to errors, showing one failed run](screenshot-errors.png)

The same runs as model calls. Each row is one `gen_ai.chat` span with the reply it produced.

![Sentry LLM Calls table with the model's replies](screenshot-llm-calls.png)

One trace end to end: the request, the MCP child process, the LangGraph run, the model call, the tool call, then the model call that writes the proposal. The panel on the right is one model call: 291 input and 159 output tokens, 835 ms, and the exact prompt the agent sent.

![Sentry trace waterfall for one agent run, with a model call open](screenshot-trace.png)

## Bonus: the agent does not always read the documents

The dashboard counts tool calls next to runs, and the numbers do not match: 37 tool calls for 59 runs. Some of those runs are one-turn runs that never searched; the agent proposed an issue straight from what the model already knew. That is not a crash, and the allow-check still keeps it inside the one repository, but it is the opposite of what the product claims to be. I have not fixed it yet. Making the graph require at least one search before it accepts a final proposal is a small change, and now I have the counter that tells me whether it worked.

## What I would tell someone starting this

Trace the model call yourself if your provider is not one of the SDKs Sentry instruments. The attributes are documented and the payoff is immediate: token counts, prompts and replies next to your own spans, on the same trace as the HTTP request that caused them. And look at the failure rate, not just the failures. Mine was 1 in 10, which is easy to miss in a demo and impossible to miss in a chart.
