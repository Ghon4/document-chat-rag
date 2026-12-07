# Document chat

Ask questions about a set of documents and get an answer built only from them, with the chunks it used and the file each came from. Ask something the documents do not cover and it says so instead of guessing.

[![tests](https://github.com/Ghon4/document-chat-rag/actions/workflows/tests.yml/badge.svg)](https://github.com/Ghon4/document-chat-rag/actions/workflows/tests.yml)

Write-ups: [document chat](https://ghon4.github.io/ai-projects/work/document-chat-rag/), and the [bounded agent](https://ghon4.github.io/ai-projects/work/bounded-agent/) that proposes a GitHub issue from the same documents and creates it only after a person approves it.

## Numbers

The eval is 53 questions, every one scored in code: 32 have an answer in the documents and 21 must be refused. The committed run is the one of 3 Dec 2026 with `gemini-3.5-flash-lite`; `evals/report.md` has every question and `evals/results.json` is the record behind it.

- **53 of 53** questions passed every check that applies to them: refusal, citation and groundedness.
- **21 of 21 refusals correct**: 12 near-miss questions that name the corpus but ask for something it does not cover, and 9 off-topic ones. None was answered.
- **4.1 s mean and 18.4 s max** per question end to end, with the chat call at about 0.9 s and the embedding call at about 0.5 s (medians).
- **1138 backend and 181 client tests**, no network in the default run.

[Run the eval](#run-the-eval) has the method, and `eval --check` is the gate: it fails a run when a question that used to pass stops passing.

## What it refuses, and why

The questions I care most about are the near misses. They are about these documents, most of their words are in them, and the answer is not: that is where a retrieval system makes something up. The eval has 12 of them and all 12 are refused. The decision is made in code before the model is asked anything. If no chunk is closer than 0.6, the answer is one fixed line, the model is never called, and the same question gets the same answer every time. When chunks are sent, the model may combine facts from different excerpts, but it must refuse unless together they cover every part of the question. An answer that reads well and cannot be checked costs more than "I do not have that in the ingested documents".

## Screens and recordings

| Answer with sources | Answer from another file |
| --- | --- |
| ![Ask screen answering where the FastAPI docs are, citing chunks of fastapi-first-steps.md](docs/img/02-fastapi-answer.png) | ![Ask screen answering how to add a dependency with uv, citing chunks of uv-projects.md](docs/img/04-uv-answer.png) |

| Refusal | Documents |
| --- | --- |
| ![Ask screen with the refusal card for a question the documents do not cover](docs/img/05-refusal.png) | ![Documents screen listing the stored files with chunk counts](docs/img/06-documents.png) |

Two screen recordings are attached to the [v0.2.0 release](https://github.com/Ghon4/document-chat-rag/releases/tag/v0.2.0): the 58-second document chat (a question, a cited answer, a citation, the refusal, the Documents tab) and the 53-second bounded agent (a proposal, one approved issue, the audit rows, an out-of-bounds goal refused).

### Proof it ran

On 3 Dec 2026 the agent ran end to end against the live GitHub API. A goal typed into the app became a proposal, one tap on Approve sent exactly one request, and issue #2 appeared in this repository. The run recorded on 4 Dec 2026 approved one proposal the same way and created issue #3, which the clip attached to v0.2.0 shows. Approving the same proposal again returned the stored result and created no duplicate. The audit log recorded one row per decision:

| Decision | What it means |
| --- | --- |
| proposed | The draft passed the allow-check and waited for a person |
| executed | Approved, one request sent, one issue created (issue #2, then issue #3) |
| rejected | Refused in the app, nothing sent |
| refused | An out-of-bounds goal (a different repo) turned away with a 403, nothing sent |

The same limits are exercised automatically by the injection suite in docs/injection-tests.md: 1138 backend tests and 181 client tests. The default test run touches no network; the only networked runs are the demo itself and the database-marked tests, which are skipped by default.

![Proposal detail screen with the proposal awaiting approval](docs/demo/02-proposal-detail-pending.png)

![Actions tab after the approved proposal was executed](docs/demo/03b-actions-tab-executed.png)

![Browser showing GitHub issue #2 created by the agent](docs/demo/04-github-issue-browser.png)

![Actions tab after the proposal was rejected](docs/demo/06b-actions-tab-rejected.png)

![Refusal card for an out-of-bounds goal](docs/demo/07-out-of-bounds-refusal.png)

## What it does

- `POST /chat` and `POST /chat/stream` (server-sent events): plain chat with the model. Blank and oversized messages (over 2000 characters) are rejected with 422.
- `POST /ask`: answers only from retrieved chunks, returns the chunks it used as `sources`, and refuses (`grounded: false`, no model call) when nothing close enough is found.
- `POST /ask/stream`: the same grounded answer as server-sent events. A question the documents do not cover comes back as one `refusal` event with no model call; otherwise the answer arrives as `delta` events, then one `sources` event, then `done`. When the model provider is rate limiting, the search step answers 429 instead of 502, and a failure after the answer started is an `error` event.
- `GET /documents`: the files stored for a user, with chunk counts.
- Per-user isolation: every chunk has an owner, and every query filters on it. A user never sees another user's documents.
- Command line tools to create the table, ingest the corpus, search it, and run a scored eval.
- Every model call has a timeout and a bounded retry, and logs its latency and token counts.

## Architecture

```mermaid
flowchart LR
    app["Flutter client<br/>Chat / Ask / Documents"] -->|HTTP, SSE| api["FastAPI backend<br/>src/python_ai"]
    api -->|"embed question"| llm["Gemini API<br/>chat + embeddings"]
    api -->|"cosine search, filtered by owner"| db[("Neon Postgres<br/>pgvector")]
    api -->|"question + retrieved chunks"| llm
    cli["CLI: migrate, ingest,<br/>search, eval"] -->|"embed chunks"| llm
    cli -->|"read / write chunks"| db
    corpus["corpus/*.md"] --> cli
```

An `/ask` request goes through these steps:

1. The question is embedded.
2. The closest chunks of that user are fetched from pgvector. If the question asks two things at once ("how do I X, and how do I Y"), each part is searched on its own as well, and the closest chunks of every part are added, so one part cannot crowd the other out (`split_question` in `src/python_ai/ask.py`).
3. Chunks farther than `MAX_DISTANCE` (0.6, in `src/python_ai/ask.py`) are dropped. If none are left, the answer is the refusal text and the model is not called.
4. Otherwise the chunks and the question go to the chat model, which is told to answer only from them. It may combine facts from different excerpts and name the file of each one it used; it must refuse unless the excerpts together cover every part of the question.
5. The reply is validated and returned with the chunks it was built from.

The model sits behind a small provider interface (`src/python_ai/llm.py`, with the Gemini implementation in `src/python_ai/providers/gemini.py`), so tests use a fake and the backend does not depend on one vendor's SDK.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- A Gemini API key (the free tier is enough)
- A Postgres database with the pgvector extension. This project uses a free [Neon](https://neon.com) project.
- Flutter, only for the `client/` app
- Docker, only if you want to run the backend in a container (optional)

## Setup from scratch

1. Clone and install:

```bash
git clone https://github.com/Ghon4/document-chat-rag.git
cd document-chat-rag
uv sync
```

2. Create a [Neon](https://neon.com) project and copy its connection string. Create an API key for the Gemini API in [Google AI Studio](https://aistudio.google.com/apikey).

3. Copy `.env.example` to `.env` (`cp .env.example .env`, or `Copy-Item .env.example .env` in PowerShell) and fill in your own values. `.env` is ignored by git; never commit it.

| Variable | Required | Meaning |
| --- | --- | --- |
| `LLM_API_KEY` | yes | Your Gemini API key |
| `DATABASE_URL` | yes | Your Neon connection string, in the form `postgresql://user:password@host/dbname?sslmode=require` |
| `LLM_BASE_URL` | no | OpenAI-compatible endpoint. Default: `https://generativelanguage.googleapis.com/v1beta/openai` |
| `LLM_MODEL` | no | Chat model for `/chat`, `/chat/stream` and `/ask`. `.env.example` sets `gemini-3.5-flash-lite`, which matches the committed eval report. Unset or blank falls back to `gemini-3.1-flash-lite` |
| `LLM_EMBEDDING_MODEL` | no | Embedding model. Default: `gemini-embedding-001` |
| `LLM_TIMEOUT_SECONDS` | no | Longest wait for one model attempt. Default: 20 |
| `GITHUB_REPO` | no | The one repository the agent may propose an issue for, as `owner/name`. Without it the agent endpoints answer 503 |
| `GITHUB_TOKEN` | no | A fine-grained token for that repository with only Issues: Read and write. Only `POST /agent/execute` uses it; without it that endpoint answers 503 |

A 503, a timeout or any other temporary model failure is retried twice, with the wait doubling between tries.

4. Enable pgvector once per database. Run this in the Neon SQL editor:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

5. Create the table. The vector size is read from one real embedding:

```bash
uv run python -m python_ai.cli migrate
```

It is safe to run again. On a table from before owners existed, it adds the `owner` column (existing chunks become `public`'s) and widens the unique key to `(owner, source, chunk_index)`. The schema is in `src/python_ai/sql/schema.sql`; the upgrade is `src/python_ai/sql/add_owner.sql`. The same command creates the `proposals` and `audit_log` tables for the agent (`src/python_ai/sql/agent_tables.sql`).

## Run the backend

```bash
uv run uvicorn python_ai.main:app --reload --host 0.0.0.0 --port 8000 --env-file .env
```

The server does not read `.env` by itself, so `--env-file .env` is needed. The interactive docs are at <http://127.0.0.1:8000/docs>.

CORS is open so browser clients (including Flutter on Chrome) can call the API from localhost.

### With Docker (optional)


**Live demo: [document-chat-rag.pages.dev](https://document-chat-rag.pages.dev/)**

Ask questions about a set of documents and get an answer built only from them, with the chunks it used and the file each came from. Ask something the documents do not cover and it says so instead of guessing.

![The Ask screen answering a question about the FastAPI docs, with the five chunks it cited](docs/img/ask-answer.png)

The demo runs on free tiers, so the first question after a quiet spell waits about half a minute for the API to wake, and once the model's free daily quota is spent the app says it is rate limited instead of answering.

[![tests](https://github.com/Ghon4/document-chat-rag/actions/workflows/tests.yml/badge.svg)](https://github.com/Ghon4/document-chat-rag/actions/workflows/tests.yml)

Write-ups: [document chat](https://ghon4.github.io/ai-projects/work/document-chat-rag/), and the [bounded agent](https://ghon4.github.io/ai-projects/work/bounded-agent/) that proposes a GitHub issue from the same documents and creates it only after a person approves it.

## Numbers

The eval is 53 questions, every one scored in code: 32 have an answer in the documents and 21 must be refused. The committed run is the one of 3 Dec 2026 with `gemini-3.5-flash-lite`; `evals/report.md` has every question and `evals/results.json` is the record behind it.

- **53 of 53** questions passed every check that applies to them: refusal, citation and groundedness.
- **21 of 21 refusals correct**: 12 near-miss questions that name the corpus but ask for something it does not cover, and 9 off-topic ones. None was answered.
- **4.1 s mean and 18.4 s max** per question end to end, with the chat call at about 0.9 s and the embedding call at about 0.5 s (medians).
- **1138 backend and 181 client tests**, no network in the default run.

[Run the eval](#run-the-eval) has the method, and `eval --check` is the gate: it fails a run when a question that used to pass stops passing.

## What it refuses, and why

The questions I care most about are the near misses. They are about these documents, most of their words are in them, and the answer is not: that is where a retrieval system makes something up. The eval has 12 of them and all 12 are refused. The decision is made in code before the model is asked anything. If no chunk is closer than 0.6, the answer is one fixed line, the model is never called, and the same question gets the same answer every time. When chunks are sent, the model may combine facts from different excerpts, but it must refuse unless together they cover every part of the question. An answer that reads well and cannot be checked costs more than "I do not have that in the ingested documents".

## Screens and recordings

| Answer with sources | On a 375px screen |
| --- | --- |
| ![Ask screen answering how to add a dependency with uv, citing chunks of uv-projects.md](docs/img/answer-uv.png) | ![The same Ask screen on a phone, answer and sources stacked](docs/img/ask-answer-mobile.png) |

| Refusal | Documents |
| --- | --- |
| ![Ask screen refusing a near-miss question about dependency injection in FastAPI](docs/img/refusal.png) | ![Documents screen listing the stored files with chunk counts](docs/img/documents.png) |

Two screen recordings are attached to the [v0.2.0 release](https://github.com/Ghon4/document-chat-rag/releases/tag/v0.2.0): the 58-second document chat (a question, a cited answer, a citation, the refusal, the Documents tab) and the 53-second bounded agent (a proposal, one approved issue, the audit rows, an out-of-bounds goal refused).

### Proof it ran

On 3 Dec 2026 the agent ran end to end against the live GitHub API. A goal typed into the app became a proposal, one tap on Approve sent exactly one request, and issue #2 appeared in this repository. The run recorded on 4 Dec 2026 approved one proposal the same way and created issue #3, which the clip attached to v0.2.0 shows. Approving the same proposal again returned the stored result and created no duplicate. The audit log recorded one row per decision:

| Decision | What it means |
| --- | --- |
| proposed | The draft passed the allow-check and waited for a person |
| executed | Approved, one request sent, one issue created (issue #2, then issue #3) |
| rejected | Refused in the app, nothing sent |
| refused | An out-of-bounds goal (a different repo) turned away with a 403, nothing sent |

The same limits are exercised automatically by the injection suite in docs/injection-tests.md: 1138 backend tests and 181 client tests. The default test run touches no network; the only networked runs are the demo itself and the database-marked tests, which are skipped by default.

![Proposal detail screen with the proposal awaiting approval](docs/demo/02-proposal-detail-pending.png)

![Actions tab after the approved proposal was executed](docs/demo/03b-actions-tab-executed.png)

![Browser showing GitHub issue #2 created by the agent](docs/demo/04-github-issue-browser.png)

![Actions tab after the proposal was rejected](docs/demo/06b-actions-tab-rejected.png)

![Refusal card for an out-of-bounds goal](docs/demo/07-out-of-bounds-refusal.png)

## What it does

- `POST /chat` and `POST /chat/stream` (server-sent events): plain chat with the model. Blank and oversized messages (over 2000 characters) are rejected with 422.
- `POST /ask`: answers only from retrieved chunks, returns the chunks it used as `sources`, and refuses (`grounded: false`, no model call) when nothing close enough is found.
- `POST /ask/stream`: the same grounded answer as server-sent events. A question the documents do not cover comes back as one `refusal` event with no model call; otherwise the answer arrives as `delta` events, then one `sources` event, then `done`. When the model provider is rate limiting, the search step answers 429 instead of 502, and a failure after the answer started is an `error` event.
- `GET /documents`: the files stored for a user, with chunk counts.
- Per-user isolation: every chunk has an owner, and every query filters on it. A user never sees another user's documents.
- Command line tools to create the table, ingest the corpus, search it, and run a scored eval.
- Every model call has a timeout and a bounded retry, and logs its latency and token counts.

## Architecture

```mermaid
flowchart LR
    app["Flutter client<br/>Chat / Ask / Documents"] -->|HTTP, SSE| api["FastAPI backend<br/>src/python_ai"]
    api -->|"embed question"| llm["Gemini API<br/>chat + embeddings"]
    api -->|"cosine search, filtered by owner"| db[("Neon Postgres<br/>pgvector")]
    api -->|"question + retrieved chunks"| llm
    cli["CLI: migrate, ingest,<br/>search, eval"] -->|"embed chunks"| llm
    cli -->|"read / write chunks"| db
    corpus["corpus/*.md"] --> cli
```

An `/ask` request goes through these steps:

1. The question is embedded.
2. The closest chunks of that user are fetched from pgvector. If the question asks two things at once ("how do I X, and how do I Y"), each part is searched on its own as well, and the closest chunks of every part are added, so one part cannot crowd the other out (`split_question` in `src/python_ai/ask.py`).
3. Chunks farther than `MAX_DISTANCE` (0.6, in `src/python_ai/ask.py`) are dropped. If none are left, the answer is the refusal text and the model is not called.
4. Otherwise the chunks and the question go to the chat model, which is told to answer only from them. It may combine facts from different excerpts and name the file of each one it used; it must refuse unless the excerpts together cover every part of the question.
5. The reply is validated and returned with the chunks it was built from.

The model sits behind a small provider interface (`src/python_ai/llm.py`, with the Gemini implementation in `src/python_ai/providers/gemini.py`), so tests use a fake and the backend does not depend on one vendor's SDK.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- A Gemini API key (the free tier is enough)
- A Postgres database with the pgvector extension. This project uses a free [Neon](https://neon.com) project.
- Flutter, only for the `client/` app
- Docker, only if you want to run the backend in a container (optional)

## Setup from scratch

1. Clone and install:

```bash
git clone https://github.com/Ghon4/document-chat-rag.git
cd document-chat-rag
uv sync
```

2. Create a [Neon](https://neon.com) project and copy its connection string. Create an API key for the Gemini API in [Google AI Studio](https://aistudio.google.com/apikey).

3. Copy `.env.example` to `.env` (`cp .env.example .env`, or `Copy-Item .env.example .env` in PowerShell) and fill in your own values. `.env` is ignored by git; never commit it.

| Variable | Required | Meaning |
| --- | --- | --- |
| `LLM_API_KEY` | yes | Your Gemini API key |
| `DATABASE_URL` | yes | Your Neon connection string, in the form `postgresql://user:password@host/dbname?sslmode=require` |
| `LLM_BASE_URL` | no | OpenAI-compatible endpoint. Default: `https://generativelanguage.googleapis.com/v1beta/openai` |
| `LLM_MODEL` | no | Chat model for `/chat`, `/chat/stream` and `/ask`. `.env.example` sets `gemini-3.5-flash-lite`, which matches the committed eval report. Unset or blank falls back to `gemini-3.1-flash-lite` |
| `LLM_EMBEDDING_MODEL` | no | Embedding model. Default: `gemini-embedding-001` |
| `LLM_TIMEOUT_SECONDS` | no | Longest wait for one model attempt. Default: 20 |
| `GITHUB_REPO` | no | The one repository the agent may propose an issue for, as `owner/name`. Without it the agent endpoints answer 503 |
| `GITHUB_TOKEN` | no | A fine-grained token for that repository with only Issues: Read and write. Only `POST /agent/execute` uses it; without it that endpoint answers 503 |

A 503, a timeout or any other temporary model failure is retried twice, with the wait doubling between tries.

4. Enable pgvector once per database. Run this in the Neon SQL editor:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

5. Create the table. The vector size is read from one real embedding:

```bash
uv run python -m python_ai.cli migrate
```

It is safe to run again. On a table from before owners existed, it adds the `owner` column (existing chunks become `public`'s) and widens the unique key to `(owner, source, chunk_index)`. The schema is in `src/python_ai/sql/schema.sql`; the upgrade is `src/python_ai/sql/add_owner.sql`. The same command creates the `proposals` and `audit_log` tables for the agent (`src/python_ai/sql/agent_tables.sql`).

## Run the backend

```bash
uv run uvicorn python_ai.main:app --reload --host 0.0.0.0 --port 8000 --env-file .env
```

The server does not read `.env` by itself, so `--env-file .env` is needed. The interactive docs are at <http://127.0.0.1:8000/docs>.

CORS is open so browser clients (including Flutter on Chrome) can call the API from localhost.

### With Docker (optional)

The `Dockerfile` builds the backend on `python:3.12-slim` and installs the locked dependencies with uv. `docker-compose.yml` runs only that one service. The Dockerfile and docker-compose.yml have not been built or run yet. There is no database container on purpose: the data lives in the hosted Neon project and `DATABASE_URL` in `.env` points at it, so a local Postgres would only be a second copy to keep in sync.

```bash
docker compose up --build
```

The compose file passes `.env` to the container as environment variables, so create it first (see "Setup from scratch"). The API is then on <http://127.0.0.1:8000>. Stop it with `docker compose down`.

`.env` is excluded from the image by `.dockerignore`. The CLI tools (migrate, ingest, search, eval) are run from the host with uv, as shown below; the image holds only the API.

## Ingest the documents

The Markdown files in `corpus/` are split into chunks, embedded and stored. Every chunk has an owner, a plain text name; `--owner` defaults to `public`.

```bash
uv run python -m python_ai.cli ingest
```

To keep the same files for another user:

```bash
uv run python -m python_ai.cli ingest --owner alice
```

Running it again skips unchanged files, replaces changed ones and removes the chunks of deleted ones. It prints one line per file. The free Gemini tier rate-limits embeddings, so ingest sends small batches, pauses a second between requests and waits out 429 replies (up to ten minutes per request); one run can take a few minutes. If it is stopped anyway, run it again: files already stored are skipped.

To check what is stored, search from the command line. It prints the closest chunks as `distance  file#chunk  text`:

```bash
uv run python -m python_ai.cli search "how do fixtures work" -k 5 --owner alice
```

## Ask a question

```bash
curl -X POST http://127.0.0.1:8000/ask -H "Content-Type: application/json" -d '{"question": "How do I share a fixture between test files?", "user": "public"}'
```

The body is `{ "question": "...", "user": "...", "k": 5 }`. `question` and `user` are required and not blank; `k` (1 to 20) is optional. `user` is the owner name the documents were ingested under, so `public` reaches the default corpus. Any other name only sees what was ingested with `--owner` for it, and gets the refusal if nothing was. The response is:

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

When nothing is close enough, the answer is `I do not have that in the ingested documents.` with `grounded: false` and no sources.

### Streamed

`POST /ask/stream` takes the same body as `/ask` and answers with server-sent events. `-N` turns off curl's buffering, so the pieces print as they arrive:

```bash
curl -N -X POST http://127.0.0.1:8000/ask/stream -H "Content-Type: application/json" -d '{"question": "How do I share a fixture between test files?", "user": "public"}'
```

Each event is one JSON object on a `data:` line:

| Event | When | Payload |
| --- | --- | --- |
| `refusal` | Nothing was close enough, or the model refused | `answer`: the refusal text |
| `delta` | Each piece of the answer, in order | `text` |
| `sources` | Once, after the last word | `sources`: the same chunk list `/ask` returns |
| `done` | Once, at the end | `source` |
| `error` | The model failed part-way | `message` |

A refusal is a single `refusal` event and the stream ends there: no deltas, no sources and no `done`, because no model was called. The search and the distance check run before anything is streamed, so a question the documents do not cover comes back in one round trip instead of after the wait for an answer. A stream that fails part-way sends `error` in place of `sources` and `done`, and the reply is never restarted.

`GET /documents?user=public` returns the files stored for that user, sorted by name:

```json
{ "documents": [{ "source": "pytest-fixtures.md", "chunks": 6 }] }
```

## Run the eval

`evals/golden.json` holds 53 questions, all asked as the `public` user. Each has a `kind`:

| Kind | Questions | Expected | What it tests |
| --- | --- | --- | --- |
| `direct` | 20 | answer | One document answers it; the file that must be cited is named. |
| `multi-part` | 12 | answer | Compound phrasing ("how do I X, and how do I Y"). The answer is in the corpus, but a single search tends to find only one half. The file that must be cited is the main one; a few parts also need a second file. |
| `near-miss` | 12 | refuse | About FastAPI, Pydantic, pytest or uv, but asks for something the corpus does not cover (OAuth2, `Depends`, `BaseSettings`, `monkeypatch`, `uv venv`, ...). Most of the question's words match the corpus, so these catch retrieval that is too eager. |
| `off-topic` | 9 | refuse | Nothing to do with the corpus (the capital of Australia, Django migrations, Celery, ...). |

The eval sends every question through the same code `/ask` uses and scores each one without a model judging it:

- **refusal**: refused exactly when the golden set says so;
- **citation**: the expected file is among the cited sources (answerable questions);
- **groundedness**: at least `GROUNDEDNESS_THRESHOLD` (0.5, in `src/python_ai/evals.py`) of the answer's distinct content words appear in the chunks it cites (answerable questions).

A question passes when every check that applies to it passes. The golden set may grow but the loader refuses fewer than 50 questions, or fewer than 5 of any kind, and it checks that every expected source is a real corpus file before any model call.

```bash
uv run python -m python_ai.cli eval
```

The options are `--golden` (default `evals/golden.json`), `--report` (default `evals/report.md`), `--results` (default `evals/results.json`) and `--pause` (seconds between questions, default 4). It needs `DATABASE_URL`, `LLM_API_KEY` and the corpus already ingested for `public`. It prints one line per question, then the totals, the totals per kind and what changed, and writes two files:

- `evals/results.json` is the record of the run: the settings, the totals, the totals per kind, and for every question what was asked, what came back (answer, cited files, error), each check and the latency. It is what tools should read.
- `evals/report.md` is generated from that file and the previous results, so the two always agree.

A run costs about 77 embeddings (53 questions, plus one per part of each multi-part question) and at most 53 model calls, and takes several minutes: embeddings wait out 429 replies, and a failed model call is tried again after 30 seconds, up to three attempts. It fits the free tier. Run it after changing the prompt, the threshold, retrieval, chunking or the corpus, and commit `results.json` and `report.md` with the change. The committed files were produced with `LLM_MODEL=gemini-3.5-flash-lite`; set the same value to compare like with like.

### How to read the report

- **Totals**: each check over the questions it applies to. Citation and groundedness do not apply to questions that must be refused.
- **By kind**: questions that passed every check, per kind. A drop in `near-miss` means the system answers things it should refuse; a drop in `multi-part` means compound questions lose half their evidence again.
- **Change since the previous results**: compared question by question (matched by their text) with the `results.json` that was on disk before this run replaced it. *New passes* failed before and pass now. *New failures* passed before and fail now; these are the regressions. *Unchanged* counts the rest. Questions added to or removed from the golden set are listed apart and never count as regressions.
- **Per question** and **Worst failures**: every row, and the five worst failures with the full answer that was given.

### The regression gate

```bash
uv run python -m python_ai.cli eval --check
```

`--check` runs the same questions, prints the totals and the delta, and exits with code 1 if any question that passed in the committed `results.json` now fails (an error with no response counts as a failure). A question that failed before, a question that is new, and a question that was removed never fail the check. It writes nothing, so a failing run cannot become the new baseline; run `eval` without `--check` to refresh `results.json` and `report.md` once the change is accepted. It stops before any model call if `results.json` is missing or unreadable, so create it with a plain run first.

### Debugging one question

```bash
uv run python -m python_ai.cli eval --only 26,29 --show-chunks
```

`--only` takes question numbers as they are counted in `golden.json` (the numbers in `report.md`). It runs just those questions, prints the same per-question lines and the totals of that subset, and writes nothing: it does not read or replace `results.json` and `report.md`, and it cannot be combined with `--check`. It costs one model call per question. `--show-chunks` works with any run. Before each question's result it prints the parts the question was split into and every chunk retrieved, closest first: distance, `file#chunk`, the first Markdown heading in the chunk (else its first line), and which search brought it in (`whole question`, `part 1`, `part 2`). A chunk further than the distance limit is marked as not sent. Use it to tell whether a refused question was missing a chunk or had the chunks and was refused anyway.

### Why the eval is not in CI

Every run calls the Gemini API with a real key and reads the real database, and the free tier limits requests per minute and per day. Putting that in CI would need a secret in the workflow, make the build slow and flaky when a 429 arrives, and spend quota on every push. The workflow in `.github/workflows/tests.yml` therefore runs only the unit tests, which use fakes and no network. The eval is a local command you run on purpose, and the gate is `eval --check` before you commit a change to retrieval, the prompt or the corpus.

## Run the Flutter app

Start the API first (see "Run the backend"), then:

```bash
cd client
flutter pub get
flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8000
```

The Android emulator reaches the host machine at `http://10.0.2.2:8000`, which is the default there; desktop, Chrome and the iOS simulator can use `http://127.0.0.1:8000`. For a physical phone, use the computer's LAN address and start the API with `--host 0.0.0.0`.

The bottom bar switches between:

- **Chat**: streaming replies, with a Retry button on errors. `ChatApi` also retries once on connection and 5xx failures.
- **Ask**: the first screen. It streams the answer from `POST /ask/stream`, shows tappable citations under the finished answer, and uses a separate card when the documents do not cover the question. A rate limit shows as a plain line, not a status code.
- **Documents**: `GET /documents`.

Ask and Documents use the user name `public`. To use another, add `--dart-define=API_USER=alice`. Run the client tests with `flutter test` inside `client/`.

## Run the tests

```bash
uv run pytest
```

Tests that need the real database are skipped by default. With `DATABASE_URL` set, run them with `uv run pytest -m database`; they create and drop their own schema, so the real `chunks` table is not touched.

`tests/test_readme.py` checks that the commands in this README still parse with the real CLI (`python -m python_ai.cli`), that the `uvicorn` target exists, and that the Dockerfile starts the same app.

## Notes

### Cost

Zero on the free tier of the Gemini API and of Neon. One `/ask` request is one embedding call plus at most one chat call, and a question with nothing close enough in the store skips the chat call. In the logged runs a chat call used roughly 1,000 to 1,600 prompt tokens (the question plus five chunks) and a few dozen completion tokens, so a paid plan would still cost very little per request, but no paid tier was used or measured.

### Latency

From the server logs of a 25-question eval run (one `/ask` is one embed call and one chat call, both logged with `latency_ms`):

| Step | Median | 90th percentile | Max |
| --- | --- | --- | --- |
| Embedding call (`embed ok`) | about 0.5 s | about 0.7 s | 0.8 s |
| Chat call (`llm call ok`) | about 0.9 s | about 1.3 s | 1.4 s |

End to end, the 53-question eval run of 3 Dec averaged 4.1 s per question (max 18.4 s), which includes the database query; the latency line of `evals/report.md` has the figure for the latest run. A multi-part question adds one embedding call per part. Those runs were against a warm database.

### Known limits

- **Free-tier rate limits.** The Gemini free tier limits requests per minute and per day. Ingest and the eval pause between requests and wait out 429 replies, so they are slow rather than broken, but a busy `/ask` endpoint can still get a 429 from the provider after its retries and return an error to the client.
- **Neon cold start.** A free Neon compute scales to zero after a few minutes without traffic. The first request after that has to wake it up and can take noticeably longer than the figures above, or fail to connect once; a second try normally works. Run a `search` or open the Documents screen before a demo.
- **Question 26 sits on the model's threshold.** The 3 Dec run refused both compound questions 26 and 29. `eval --only 26,29 --show-chunks` showed that retrieval was not the cause. For 29, both halves were in the 7 chunks sent to the model: `pydantic-models.md#81` and `#82` ("Faux immutability", `frozen=True`) and `#17` and `#18` (`extra='forbid'`). For 26, the body half was there (`fastapi-request-body.md#0`, `#3`, `#2`, `#7`, `#1`), and the validator half was there as examples only: `pydantic-validators.md#27` (a `@field_validator`), `#16` and `#25`. The chunk that explains field validators in plain words, `pydantic-validators.md#2`, was the fourth closest for the second part and fell outside the 3 kept per part. In both cases the model was told to reply with the refusal if "the excerpts do not contain the answer", and no single excerpt answered both halves, so it refused. The fix is in the prompt: facts from different excerpts may be combined in one answer, with the file name of each excerpt used, and the refusal still applies unless the excerpts together cover every part of the question. Retrieval, `MAX_DISTANCE` and the golden questions are unchanged. The near-miss (12 of 12) and off-topic (9 of 9) questions held. Three full runs after the change scored 52, 53 and 53 of 53; 29 passed every time, and 26 passed in 6 of 8 runs with the final prompt. When 26 refuses, the model says the excerpts have nothing on adding a custom validation rule to a field, which is the weak half above. Searching 5 chunks per part under the same cap of 8 brought `#2` in but pushed out `fastapi-request-body.md#1`, the chunk with the model class, and 26 passed 1 of 6 runs, so that change was reverted. Expect 26 to fail now and then; `eval --check` will name it if it fails after passing. The part-splitting is by punctuation and conjunctions, so a compound question without "and", "; " or ", and" is still searched as one. Question 26 names `fastapi-request-body.md` as its source, but its second half is covered by `pydantic-validators.md`; the source is the main file, as for the other multi-part questions.
- **One small corpus.** Eight Markdown files, and the eval measures that set only. The numbers say how the pipeline behaves on it, not how it would on other documents.
- **Users are plain names.** The `user` field is an owner label sent by the client; there is no login. It isolates data between names, but it is not authentication.

## Recording script

`docs/demo.md` has the script and checklist used to record the demo clip.

## License

[MIT](LICENSE)
