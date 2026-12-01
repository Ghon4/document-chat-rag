# One `POST /chat` request, end to end

How a normal send from the Flutter client becomes a JSON reply.

1. **UI → API client** — `ChatScreen` (in `client/lib/chat_screen.dart`) calls `ChatApi.sendMessage(message)`.
2. **HTTP call** — `ChatApi._sendOnce` (in `client/lib/chat_api.dart`) uses **Dio** to `POST /chat` with body `{"message": "..."}` against `apiBaseUrl` from `client/lib/config.dart` (Android emulator: `http://10.0.2.2:8000`).
3. **CORS middleware** — On the server, FastAPI runs `CORSMiddleware` registered in `python_ai.main` (`src/python_ai/main.py`). For a browser preflight this answers `OPTIONS /chat` with allow-origin/methods/headers. The native Flutter app does not need CORS for Dio; CORS matters for browser/web clients talking to this API.
4. **Routing** — FastAPI matches `POST /chat` to the `chat` handler in `src/python_ai/main.py`.
5. **Body validation** — The body is parsed into `ChatRequest` in `src/python_ai/schemas.py`: `message` max length 2000; `message_must_not_be_blank` strips whitespace and rejects blank values (FastAPI returns **422**). Invalid JSON/types also fail before the handler runs.
6. **Query flag** — Optional `fail` query param (`Query(False)` on `chat`). If `fail=true`, the handler raises `HTTPException(500)` and stops.
7. **Mock reply** — Otherwise `chat` calls `build_mock_reply(body.message)` in `src/python_ai/chat.py` (deterministic string from message length).
8. **Response model** — Handler returns `ChatResponse(reply=..., source="mock")` from `schemas.py`. FastAPI serializes it to JSON: `{"reply": "...", "source": "mock"}`.
9. **Client parse / retry** — Dio receives the JSON. `_sendOnce` builds a `ChatResult`. On connection/timeout or **5xx**, `sendMessage` may retry once (`maxAttempts = 2`). A **422** is not retried.

No app code changed for the Step 1 test tidy; this flow is the current mock contract.
