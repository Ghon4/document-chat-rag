# Demo: 60-second screen recording

One take, no editing. The flow is: ask a question, show the citations, ask something off-corpus, show the refusal, show the Documents screen. The Chat tab is not part of this recording.

## Before you press record

- [ ] `.env` has `LLM_API_KEY` and `DATABASE_URL`, and the corpus is ingested for `public` (`uv run python -m python_ai.cli search "fixtures" -k 1` prints a chunk).
- [ ] That search also wakes the Neon database, which scales to zero when idle. Do it a minute before recording so the first question is not slow.
- [ ] Backend running: `uv run uvicorn python_ai.main:app --reload --host 0.0.0.0 --port 8000 --env-file .env`.
- [ ] Flutter app running against it: `flutter run -d chrome --dart-define=API_BASE_URL=http://127.0.0.1:8000` (from `client/`).
- [ ] App window sized so the answer and the citations fit without scrolling; browser zoom around 110%.
- [ ] Close other windows, silence notifications, hide bookmarks and any tab that shows keys or the connection string.
- [ ] Open the Ask tab and clear any earlier answer.
- [ ] Have both questions copied, ready to paste:
  - In corpus: `How do I share a fixture between test files?`
  - Off corpus: `What is the capital of Australia?`
- [ ] Do one full dry run first, then restart the app so the screen is clean.

## The take

| Time | Do | Say |
| --- | --- | --- |
| 0:00 | Start on the Ask tab. | "This is a chat app that answers only from my documents." |
| 0:05 | Paste the in-corpus question and send. Wait for the loading state to turn into an answer. | "I ask something the documents cover." |
| 0:15 | Point at the answer. | "It answers in plain language." |
| 0:20 | Tap a citation so the source chunk opens. Read the file name. | "Every answer carries citations. This one is the exact chunk it was built from, with the file name." |
| 0:30 | Go back, paste the off-corpus question and send. | "Now something the documents do not cover." |
| 0:38 | Show the refusal card. | "It refuses instead of guessing: it says the documents do not cover it and shows no sources." |
| 0:45 | Open the Documents tab. | "These are the files stored for this user, with their chunk counts. Each user only sees their own." |
| 0:55 | Stop on the list. | "Backend is FastAPI with pgvector on Neon; the repo has the README and an eval report." |

## If something goes wrong

- A first request that hangs for several seconds is the database waking up. Keep talking, do not restart. If it errors, send again once; if the take is spoiled, start over.
- An error card instead of an answer means the backend or a key is not set. Check the server log, fix it, and record again from the start.
- Never show `.env`, the Neon connection string or the API key on screen.

## After

- [ ] Watch it once. The take should be 60 seconds or a little less, with all five parts shown: question, citations, off-corpus question, refusal, documents.
