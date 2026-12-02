# python-ai

FastAPI mock chat backend managed with [uv](https://docs.astral.sh/uv/), plus a Flutter client under `client/`.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- Flutter (for the `client/` app)

## Setup

```bash
git clone https://github.com/Ghon4/python-ai.git
cd python-ai
uv sync
```

## Run the API

```bash
uv run uvicorn python_ai.main:app --reload --host 0.0.0.0 --port 8000
```

`POST /chat` accepts `{ "message": "..." }` and returns `{ "reply": "...", "source": "mock" }`. Blank and oversized messages (over 2000 characters) are rejected with 422.

Optional query: `POST /chat?fail=true` returns a simulated `500` so clients can practice error handling and retry.

CORS is enabled so browser clients (including Chrome) can call the API from localhost.

`/chat`, `/chat/stream` and `/ask` all use the chat model named by `LLM_MODEL`. When that variable is unset or blank, the default is `gemini-3.1-flash-lite`. Each attempt waits at most `LLM_TIMEOUT_SECONDS` (default 20). A 503 is retried twice, with the wait doubling between tries, the same as a timeout or any other temporary model failure.

## Document store (Neon + pgvector)

The Markdown files in `corpus/` are split into chunks, embedded with Gemini and stored in a `chunks` table in Postgres with pgvector. Loading and searching the store is a command line; answering questions from it is `POST /ask` (below).

Every chunk has an owner, a plain text name. Ingest and search take `--owner` and default to `public`.

1. Put `DATABASE_URL` (and `LLM_API_KEY`) in `.env`. See `.env.example`.
2. Once per database, run `CREATE EXTENSION IF NOT EXISTS vector;` in the Neon SQL editor.
3. Create the table. The vector size is read from one real embedding:

```bash
uv run python -m python_ai.cli migrate
```

If the table already exists from before owners were added, the same command adds the `owner` column (existing chunks become `public`'s) and widens the unique key to `(owner, source, chunk_index)`. Running it again does nothing.

4. Load the corpus. Running it again skips unchanged files, replaces changed ones and removes the chunks of deleted ones:

```bash
uv run python -m python_ai.cli ingest
uv run python -m python_ai.cli ingest --owner alice   # the same files, kept for another owner
```

It prints one line per file as it goes. The free Gemini tier rate-limits embeddings, so ingest sends small batches, pauses a second between requests and waits out 429 replies (for up to ten minutes per request), so one run can take a few minutes. If it is stopped anyway, run it again: files already stored are skipped.

5. Search. Prints the closest chunks as `distance  file#chunk  text`:

```bash
uv run python -m python_ai.cli search "how do fixtures work" -k 5 [--owner alice]
```

The schema is in `src/python_ai/sql/schema.sql`; the upgrade for older tables is `src/python_ai/sql/add_owner.sql`.

## Ask a question

`POST /ask` answers from the stored chunks of one user and says where the answer came from. The server does not read `.env` by itself, so start it with `--env-file`:

```bash
uv run uvicorn python_ai.main:app --reload --env-file .env
```

```bash
curl -X POST http://127.0.0.1:8000/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "How do I share a fixture between test files?", "user": "public"}'
```

`user` is the owner name the documents were ingested under, so `public` reaches the default corpus. Any other name only sees what was ingested with `--owner` for it, and gets the refusal if nothing was.

The body is `{ "question": "...", "user": "...", "k": 5 }`. `question` and `user` are required and not blank; `k` (1 to 20) is optional. The response is:

```json
{
  "answer": "...",
  "sources": [
    {
      "source": "pytest-fixtures.md",
      "chunk_index": 3,
      "distance": 0.31,
      "content": "A fixture is a function that provides test data."
    }
  ],
  "grounded": true
}
```

Only chunks whose cosine distance is at most `MAX_DISTANCE` (0.6, in `src/python_ai/ask.py`) are used. If there are none, or the user has no chunks, the answer is `I do not have that in the ingested documents.` with `grounded: false`, no sources, and the chat model is not called.

## Evals

`evals/golden.json` holds 31 questions asked as the `public` user: 22 that the corpus answers (each names the file that must be cited; four of them need information from more than one chunk or file, and name the main one) and 9 that must be refused (two of them sound technical but are not covered, such as Django migrations and Celery). The eval sends them through the same code `/ask` uses and scores each one without a model judging it:

- **refusal**: refused exactly when the golden set says so;
- **citation**: the expected file is among the cited sources (answerable questions);
- **groundedness**: at least `GROUNDEDNESS_THRESHOLD` (0.5, in `src/python_ai/evals.py`) of the answer's distinct content words appear in the chunks it cites (answerable questions).

```bash
uv run python -m python_ai.cli eval [--golden evals/golden.json] [--report evals/report.md] [--pause 4]
```

It needs `DATABASE_URL`, `LLM_API_KEY` and the corpus already ingested for `public`. It prints one line per question, then the totals, and writes `evals/report.md` (totals, a per-question table, the worst failures in full). A run costs 31 embeddings and at most 22 model calls and takes a few minutes: it pauses `--pause` seconds between questions, embeddings wait out 429 replies, and a failed model call is tried again after 30 seconds, up to three attempts. Run it after changing the prompt, the threshold, chunking or the corpus, and commit the new report with the change.

## List the ingested documents

`GET /documents?user=public` returns the files stored for that user with their chunk counts, sorted by file name. It uses the same owner filter as `/ask`, so a user only sees their own files.

```json
{ "documents": [{ "source": "pytest-fixtures.md", "chunks": 6 }] }
```

## Run checks

```bash
uv run pytest
```

Tests that need the real database are skipped by default. With `DATABASE_URL` set, run them with:

```bash
uv run pytest -m database
```

They create and drop their own schema, so the real `chunks` table is not touched.

## Flutter client

```bash
cd client
flutter pub get
flutter run
```

Android emulator reaches the host machine at `http://10.0.2.2:8000`. Desktop, Chrome, and the iOS simulator can use `http://127.0.0.1:8000`. The app can send `?fail=true` and shows a Retry button on errors; `ChatApi` also retries once on connection and 5xx failures.

The bottom bar switches between Chat (streaming), Ask (`POST /ask`, with tappable citations and a separate card when the documents do not cover the question) and Documents (`GET /documents`). Ask and Documents use the user name `public`; to use another, run with `--dart-define=API_USER=alice`. Start the API with `--env-file .env` first (see "Ask a question"), then for example:

```bash
flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8000
```
