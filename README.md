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

## Document store (Neon + pgvector)

The Markdown files in `corpus/` are split into chunks, embedded with Gemini and stored in a `chunks` table in Postgres with pgvector. There is no endpoint for this yet; it is a command line.

1. Put `DATABASE_URL` (and `LLM_API_KEY`) in `.env`. See `.env.example`.
2. Once per database, run `CREATE EXTENSION IF NOT EXISTS vector;` in the Neon SQL editor.
3. Create the table. The vector size is read from one real embedding:

```bash
uv run python -m python_ai.cli migrate
```

4. Load the corpus. Running it again skips unchanged files, replaces changed ones and removes the chunks of deleted ones:

```bash
uv run python -m python_ai.cli ingest
```

It prints one line per file as it goes. The free Gemini tier rate-limits embeddings, so ingest sends small batches, pauses a second between requests and waits out 429 replies (for up to ten minutes per request), so one run can take a few minutes. If it is stopped anyway, run it again: files already stored are skipped.

5. Search. Prints the closest chunks as `distance  file#chunk  text`:

```bash
uv run python -m python_ai.cli search "how do fixtures work" -k 5
```

The schema is in `src/python_ai/sql/schema.sql`.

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
