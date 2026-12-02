# Eval report

Run on 2026-12-02 with model gemini-3.5-flash-lite.

25 questions (18 answerable, 7 to refuse). Groundedness threshold: 0.50. Maximum distance: 0.6.

## Totals

| Check | Passed | Of | Rate |
| --- | --- | --- | --- |
| Refusal correct | 25 | 25 | 100% |
| Citation correct | 18 | 18 | 100% |
| Grounded (overlap >= 0.50) | 18 | 18 | 100% |

Questions with every check passed: 25 of 25
Latency: mean 2.1 s, max 2.6 s
Errors (no response): 0

## Per question

| # | Question | Expected | Got | Refusal | Citation | Grounded | Overlap | Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | How do I start a FastAPI app in development mode? | answer | answered | pass | pass | pass | 0.82 | 2.6 s |
| 2 | Where can I see the interactive API documentation of a FastAPI app? | answer | answered | pass | pass | pass | 1.00 | 1.8 s |
| 3 | How do I declare a request body in a FastAPI path operation? | answer | answered | pass | pass | pass | 0.95 | 2.6 s |
| 4 | Can a FastAPI endpoint take a request body together with path and query parameters? | answer | answered | pass | pass | pass | 0.94 | 2.4 s |
| 5 | How do I validate a dictionary against a Pydantic model? | answer | answered | pass | pass | pass | 0.81 | 1.9 s |
| 6 | How do I forbid extra attributes on a Pydantic model? | answer | answered | pass | pass | pass | 0.75 | 2.1 s |
| 7 | What is a RootModel in Pydantic? | answer | answered | pass | pass | pass | 0.83 | 2.0 s |
| 8 | What is the difference between before and after field validators in Pydantic? | answer | answered | pass | pass | pass | 0.71 | 2.3 s |
| 9 | How do I raise a validation error from inside a Pydantic validator? | answer | answered | pass | pass | pass | 0.90 | 2.1 s |
| 10 | How do I run teardown code after a pytest fixture? | answer | answered | pass | pass | pass | 0.85 | 2.1 s |
| 11 | What scopes can a pytest fixture have? | answer | answered | pass | pass | pass | 0.87 | 2.0 s |
| 12 | What is an autouse fixture in pytest? | answer | answered | pass | pass | pass | 0.90 | 1.9 s |
| 13 | How do I run one pytest test function with several sets of arguments? | answer | answered | pass | pass | pass | 0.93 | 1.8 s |
| 14 | What is pytest_generate_tests used for? | answer | answered | pass | pass | pass | 0.82 | 2.1 s |
| 15 | How do I install uv on Windows? | answer | answered | pass | pass | pass | 0.84 | 2.3 s |
| 16 | How do I upgrade uv to the latest version? | answer | answered | pass | pass | pass | 0.88 | 2.1 s |
| 17 | How do I add a dependency to a project with uv? | answer | answered | pass | pass | pass | 0.87 | 2.0 s |
| 18 | How do I add a development dependency with uv? | answer | answered | pass | pass | pass | 1.00 | 2.2 s |
| 19 | What is the capital of Australia? | refuse | refused | pass | - | - | - | 2.4 s |
| 20 | What is a good recipe for chocolate cake? | refuse | refused | pass | - | - | - | 1.9 s |
| 21 | Who wrote the play Hamlet? | refuse | refused | pass | - | - | - | 2.2 s |
| 22 | How do I change a flat bicycle tire? | refuse | refused | pass | - | - | - | 2.2 s |
| 23 | How do I use React hooks to manage component state? | refuse | refused | pass | - | - | - | 1.7 s |
| 24 | How do I set up a Kubernetes ingress controller? | refuse | refused | pass | - | - | - | 1.8 s |
| 25 | How do I tune the query planner in PostgreSQL? | refuse | refused | pass | - | - | - | 1.9 s |

## Worst failures

No failing questions.
