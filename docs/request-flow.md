# Request flow

Every screen calls the API through `ChatApi` (`client/lib/chat_api.dart`). The base URL comes from `client/lib/config.dart` (`10.0.2.2:8000` on the Android emulator, `127.0.0.1:8000` elsewhere). `CORSMiddleware` in `src/python_ai/main.py` answers browser preflight requests. A native app does not need it; a web build does.

## Chat

The Chat screen streams. `POST /chat` is the same call without streaming.

1. `ChatScreen` calls `ChatApi.streamMessage` (`client/lib/chat_screen.dart`).
2. That posts `{"message": "..."}` to `POST /chat/stream` and reads the server-sent events. `?fail=true` asks the server to fail on purpose.
3. FastAPI routes it to `chat_stream()` in `main.py`.
4. The body is parsed into `ChatRequest` (`src/python_ai/schemas.py`). Over 2000 characters is rejected, a blank message is rejected, and surrounding whitespace is stripped. A bad body returns 422 before the handler runs.
5. With `?fail=true`, the handler raises a 500. Otherwise `GeminiProvider.stream` sends the message, and `stream_events` turns each piece into a `delta` event, then a `done` event (or an `error` event).
6. The stream does not retry: a half-shown reply cannot be restarted. The screen's Retry button sends the message again.
7. `POST /chat` goes to `chat()` instead. It calls `provider.complete`, validates the reply, and returns `{"reply", "source"}`. `ChatApi.sendMessage` retries that call once on a connection error or a 5xx, and never on a 422. The app does not use this path.

## Ask

1. `AskScreen` calls `ChatApi.ask` (`client/lib/ask_screen.dart`) with the question and the user name.
2. That posts `{"question", "user", "k"}` to `POST /ask`. `k` is optional.
3. FastAPI routes it to `ask()` in `main.py`. `AskRequest` rejects a blank question or user, and a `k` outside 1 to 20. A bad body returns 422.
4. `answer_question` (`src/python_ai/ask.py`) embeds the question and fetches that user's closest chunks. A compound question is also searched once per part, and the closest chunks of every part are merged in. Chunks farther than `MAX_DISTANCE` (0.6) are dropped.
5. If none are left, it returns `I do not have that in the ingested documents.` with `grounded: false` and an empty `sources` list, and the chat model is not called.
6. Otherwise the close chunks and the question go to the model. It may combine facts from different excerpts, naming the file of each, and it refuses unless the excerpts together cover every part. The reply is validated and returned with those chunks as `sources` and `grounded: true`. If the model itself answers with the refusal sentence, the response is the refusal instead.
7. A refusal is a normal response, not an error. The screen shows it on its own card. There is no automatic retry; the screen offers one.

## Ask, streamed

`POST /ask/stream` is the same answer, streamed, for the case where the wait is the problem. `AskScreen` uses it through `ChatApi.streamAsk`: the answer grows as the `delta` events arrive, and the citations appear under it once `sources` comes in. A `refusal` event shows the refusal card and drops any words that came before it. A 429 from the search step, or an `error` event, shows as a plain line with a Retry button.

1. The request body is the same `AskRequest`: `{"question", "user", "k"}`, and a bad body is a 422 before anything runs.
2. `ask_stream()` in `main.py` calls `prepare_question` (`src/python_ai/ask.py`) first: the search, the per-part searches for a compound question, and the `MAX_DISTANCE` drop. Nothing is streamed until that returns.
3. If no chunk is close enough, the response is one `refusal` event and nothing else. The model is never called, so a question the documents do not cover is answered in one round trip.
4. Otherwise the prompt is `build_prompt`, the same one `/ask` sends, and the provider streams it. `stream_reply` turns each piece into a `delta` event and validates the assembled reply at the end.
5. The assembled reply is then passed to `grounded_tail`. A reply that is the refusal sentence becomes one `refusal` event, because there is nothing to cite. Any other reply gets one `sources` event carrying the same chunk list `/ask` returns, and then `done`.
6. A failure part-way is one `error` event in place of `sources` and `done`. The reply is never restarted.
7. The events are `refusal`, `delta`, `sources`, `done` and `error`. `stream_events`, which `/chat/stream` uses, is now a call to `stream_reply` with no tail, so both endpoints share the validation and the closing of the provider's stream.

## Approvals

1. `ApprovalsScreen` (the Actions tab) calls `ChatApi.listProposals`, which sends `GET /agent/proposals?user=...`. `agent_proposals()` in `main.py` returns that user's own proposals from the `proposals` table, newest first.
2. Tapping one opens `ProposalDetailScreen`, which shows the repo, title, body and the agent's reason. Nothing has been sent to GitHub at this point.
3. Approve calls `ChatApi.approveProposal`, which posts `{"proposal_id", "user"}` to `POST /agent/execute`. `execute_proposal` (`src/python_ai/approval.py`) re-checks the allow-check, claims the proposal, makes the one GitHub call through `GitHubIssueClient`, stores the issue's URL and number, and writes an audit row. The screen shows the link. Approving an already executed proposal returns the stored result.
4. Reject calls `ChatApi.rejectProposal`, which posts to `POST /agent/reject`. The decision is stored and audited and nothing is sent.
5. A failure (GitHub refused or did not answer, or the server could not be reached) shows the server's fixed message with a Retry that repeats the same decision. A failed approval can be approved again; a rejected or executed proposal cannot be changed.

## Documents

1. `DocumentsScreen` calls `ChatApi.listDocuments` (`client/lib/documents_screen.dart`).
2. That sends `GET /documents?user=...`.
3. `documents()` in `main.py` calls `list_from_database` (`src/python_ai/documents.py`), which reads `PgStore.list_documents` with that user as the owner filter. Another user's files cannot appear.
4. The response is `{"documents": [{"source", "chunks"}, ...]}`, sorted by file name.
