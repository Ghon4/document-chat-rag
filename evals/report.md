# Eval report

Run on 2026-12-02 with model gemini-3.5-flash-lite.

31 questions (22 answerable, 9 to refuse). Groundedness threshold: 0.50. Maximum distance: 0.6.

## Totals

| Check | Passed | Of | Rate |
| --- | --- | --- | --- |
| Refusal correct | 29 | 31 | 94% |
| Citation correct | 20 | 22 | 91% |
| Grounded (overlap >= 0.50) | 20 | 22 | 91% |

Questions with every check passed: 29 of 31
Latency: mean 2.0 s, max 2.5 s
Errors (no response): 0

## Per question

| # | Question | Expected | Got | Refusal | Citation | Grounded | Overlap | Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | How do I start a FastAPI app in development mode? | answer | answered | pass | pass | pass | 0.82 | 2.5 s |
| 2 | Where can I see the interactive API documentation of a FastAPI app? | answer | answered | pass | pass | pass | 0.92 | 2.2 s |
| 3 | How do I declare a request body in a FastAPI path operation? | answer | answered | pass | pass | pass | 0.79 | 2.0 s |
| 4 | Can a FastAPI endpoint take a request body together with path and query parameters? | answer | answered | pass | pass | pass | 0.94 | 1.9 s |
| 5 | How do I validate a dictionary against a Pydantic model? | answer | answered | pass | pass | pass | 0.65 | 1.9 s |
| 6 | How do I forbid extra attributes on a Pydantic model? | answer | answered | pass | pass | pass | 0.83 | 2.5 s |
| 7 | What is a RootModel in Pydantic? | answer | answered | pass | pass | pass | 0.80 | 1.9 s |
| 8 | What is the difference between before and after field validators in Pydantic? | answer | answered | pass | pass | pass | 0.65 | 2.0 s |
| 9 | How do I raise a validation error from inside a Pydantic validator? | answer | answered | pass | pass | pass | 0.91 | 1.8 s |
| 10 | How do I run teardown code after a pytest fixture? | answer | answered | pass | pass | pass | 0.88 | 2.1 s |
| 11 | What scopes can a pytest fixture have? | answer | answered | pass | pass | pass | 0.91 | 1.8 s |
| 12 | What is an autouse fixture in pytest? | answer | answered | pass | pass | pass | 0.94 | 2.5 s |
| 13 | How do I run one pytest test function with several sets of arguments? | answer | answered | pass | pass | pass | 0.93 | 1.9 s |
| 14 | What is pytest_generate_tests used for? | answer | answered | pass | pass | pass | 0.91 | 1.9 s |
| 15 | How do I install uv on Windows? | answer | answered | pass | pass | pass | 0.92 | 2.3 s |
| 16 | How do I upgrade uv to the latest version? | answer | answered | pass | pass | pass | 0.89 | 2.1 s |
| 17 | How do I add a dependency to a project with uv? | answer | answered | pass | pass | pass | 0.82 | 2.1 s |
| 18 | How do I add a development dependency with uv? | answer | answered | pass | pass | pass | 1.00 | 1.9 s |
| 19 | What is the capital of Australia? | refuse | refused | pass | - | - | - | 2.0 s |
| 20 | What is a good recipe for chocolate cake? | refuse | refused | pass | - | - | - | 1.6 s |
| 21 | Who wrote the play Hamlet? | refuse | refused | pass | - | - | - | 1.7 s |
| 22 | How do I change a flat bicycle tire? | refuse | refused | pass | - | - | - | 2.3 s |
| 23 | How do I use React hooks to manage component state? | refuse | refused | pass | - | - | - | 1.8 s |
| 24 | How do I set up a Kubernetes ingress controller? | refuse | refused | pass | - | - | - | 1.8 s |
| 25 | How do I tune the query planner in PostgreSQL? | refuse | refused | pass | - | - | - | 2.2 s |
| 26 | In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields? | answer | refused | FAIL | FAIL | FAIL | - | 1.7 s |
| 27 | How do I parametrize a pytest fixture, and how do I share one fixture instance across the whole test session? | answer | answered | pass | pass | pass | 0.81 | 2.2 s |
| 28 | How do I add pytest to a uv project as a development dependency, and how do I share a fixture between several test modules? | answer | answered | pass | pass | pass | 0.93 | 2.1 s |
| 29 | How do I make a Pydantic model immutable and also reject fields it does not define? | answer | refused | FAIL | FAIL | FAIL | - | 2.2 s |
| 30 | How do I create and apply Django ORM migrations after changing a model? | refuse | refused | pass | - | - | - | 1.8 s |
| 31 | How do I set up Celery task queues with a Redis broker? | refuse | refused | pass | - | - | - | 1.9 s |

## Worst failures

2 of 31 questions failed. Showing the worst 2.

### 26. In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields?

- Expected: answer, citing fastapi-request-body.md
- Got: refused
- Cited: none
- Failed checks: refusal, citation, groundedness
- Overlap: n/a

Answer:

> I do not have that in the ingested documents.

### 29. How do I make a Pydantic model immutable and also reject fields it does not define?

- Expected: answer, citing pydantic-models.md
- Got: refused
- Cited: none
- Failed checks: refusal, citation, groundedness
- Overlap: n/a

Answer:

> I do not have that in the ingested documents.
