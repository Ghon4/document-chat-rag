# Eval report

Run on 2026-12-03 with model gemini-3.5-flash-lite.

53 questions (32 answerable, 21 to refuse). Groundedness threshold: 0.50. Maximum distance: 0.6.

## Totals

| Check | Passed | Of | Rate |
| --- | --- | --- | --- |
| Refusal correct | 53 | 53 | 100% |
| Citation correct | 32 | 32 | 100% |
| Grounded (overlap >= 0.50) | 32 | 32 | 100% |

Questions with every check passed: 53 of 53
Latency: mean 4.1 s, max 18.4 s
Errors (no response): 0

## By kind

| Kind | Questions | Every check passed | Rate |
| --- | --- | --- | --- |
| direct | 20 | 20 | 100% |
| multi-part | 12 | 12 | 100% |
| near-miss | 12 | 12 | 100% |
| off-topic | 9 | 9 | 100% |

## Change since the previous results

Compared with the run of 2026-12-03 (model gemini-3.5-flash-lite).

New passes: 2
- #26 In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields?
- #29 How do I make a Pydantic model immutable and also reject fields it does not define?

New failures: 0

Unchanged: 51 still passing, 0 still failing

## Per question

| # | Question | Expected | Got | Refusal | Citation | Grounded | Overlap | Latency |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | How do I start a FastAPI app in development mode? | answer | answered | pass | pass | pass | 0.79 | 13.1 s |
| 2 | Where can I see the interactive API documentation of a FastAPI app? | answer | answered | pass | pass | pass | 0.82 | 18.4 s |
| 3 | How do I declare a request body in a FastAPI path operation? | answer | answered | pass | pass | pass | 0.76 | 2.1 s |
| 4 | Can a FastAPI endpoint take a request body together with path and query parameters? | answer | answered | pass | pass | pass | 0.81 | 2.0 s |
| 5 | How do I validate a dictionary against a Pydantic model? | answer | answered | pass | pass | pass | 0.61 | 2.1 s |
| 6 | How do I forbid extra attributes on a Pydantic model? | answer | answered | pass | pass | pass | 0.80 | 3.5 s |
| 7 | What is a RootModel in Pydantic? | answer | answered | pass | pass | pass | 0.76 | 2.1 s |
| 8 | What is the difference between before and after field validators in Pydantic? | answer | answered | pass | pass | pass | 0.75 | 4.6 s |
| 9 | How do I raise a validation error from inside a Pydantic validator? | answer | answered | pass | pass | pass | 0.88 | 2.4 s |
| 10 | How do I run teardown code after a pytest fixture? | answer | answered | pass | pass | pass | 0.88 | 2.0 s |
| 11 | What scopes can a pytest fixture have? | answer | answered | pass | pass | pass | 0.85 | 1.9 s |
| 12 | What is an autouse fixture in pytest? | answer | answered | pass | pass | pass | 0.91 | 1.9 s |
| 13 | How do I run one pytest test function with several sets of arguments? | answer | answered | pass | pass | pass | 0.87 | 1.9 s |
| 14 | What is pytest_generate_tests used for? | answer | answered | pass | pass | pass | 0.84 | 2.2 s |
| 15 | How do I install uv on Windows? | answer | answered | pass | pass | pass | 0.85 | 2.2 s |
| 16 | How do I upgrade uv to the latest version? | answer | answered | pass | pass | pass | 0.86 | 1.8 s |
| 17 | How do I add a dependency to a project with uv? | answer | answered | pass | pass | pass | 0.80 | 11.8 s |
| 18 | How do I add a development dependency with uv? | answer | answered | pass | pass | pass | 0.67 | 1.9 s |
| 19 | What is the capital of Australia? | refuse | refused | pass | - | - | - | 1.6 s |
| 20 | What is a good recipe for chocolate cake? | refuse | refused | pass | - | - | - | 2.3 s |
| 21 | Who wrote the play Hamlet? | refuse | refused | pass | - | - | - | 1.7 s |
| 22 | How do I change a flat bicycle tire? | refuse | refused | pass | - | - | - | 1.9 s |
| 23 | How do I use React hooks to manage component state? | refuse | refused | pass | - | - | - | 3.1 s |
| 24 | How do I set up a Kubernetes ingress controller? | refuse | refused | pass | - | - | - | 4.9 s |
| 25 | How do I tune the query planner in PostgreSQL? | refuse | refused | pass | - | - | - | 1.8 s |
| 26 | In FastAPI, how do I declare a request body model and add my own validation rule to one of its fields? | answer | answered | pass | pass | pass | 0.88 | 6.4 s |
| 27 | How do I parametrize a pytest fixture, and how do I share one fixture instance across the whole test session? | answer | answered | pass | pass | pass | 0.67 | 4.8 s |
| 28 | How do I add pytest to a uv project as a development dependency, and how do I share a fixture between several test modules? | answer | answered | pass | pass | pass | 0.82 | 4.2 s |
| 29 | How do I make a Pydantic model immutable and also reject fields it does not define? | answer | answered | pass | pass | pass | 0.67 | 4.1 s |
| 30 | How do I create and apply Django ORM migrations after changing a model? | refuse | refused | pass | - | - | - | 7.9 s |
| 31 | How do I set up Celery task queues with a Redis broker? | refuse | refused | pass | - | - | - | 1.8 s |
| 32 | How do I uninstall uv? | answer | answered | pass | pass | pass | 0.86 | 2.1 s |
| 33 | How do I copy a Pydantic model while changing one of its fields? | answer | answered | pass | pass | pass | 0.73 | 4.6 s |
| 34 | How do I run teardown code after a pytest fixture, and what scopes can that fixture have? | answer | answered | pass | pass | pass | 0.74 | 6.7 s |
| 35 | How do I run one pytest test function with several sets of arguments, and what is the pytest_generate_tests hook used for? | answer | answered | pass | pass | pass | 0.94 | 4.3 s |
| 36 | How do I install uv on Windows, and how do I upgrade it to the latest version afterwards? | answer | answered | pass | pass | pass | 0.82 | 9.0 s |
| 37 | How do I add a dependency to a uv project, and how do I remove one again later? | answer | answered | pass | pass | pass | 0.82 | 7.1 s |
| 38 | What is the difference between before and after field validators in Pydantic, and how do I raise a validation error from inside one? | answer | answered | pass | pass | pass | 0.80 | 7.2 s |
| 39 | How do I start a FastAPI app in development mode, and where can I see its interactive API documentation? | answer | answered | pass | pass | pass | 0.71 | 4.8 s |
| 40 | Can a FastAPI endpoint take a request body together with path parameters, and how do I read the body's attributes inside the function? | answer | answered | pass | pass | pass | 0.79 | 6.0 s |
| 41 | What is a RootModel in Pydantic, and how do I copy a model while updating one of its fields? | answer | answered | pass | pass | pass | 0.76 | 5.4 s |
| 42 | How do I protect a FastAPI endpoint with OAuth2 password authentication? | refuse | refused | pass | - | - | - | 3.1 s |
| 43 | How do I use dependency injection with Depends in FastAPI? | refuse | refused | pass | - | - | - | 1.8 s |
| 44 | How do I run a background task after returning a response in FastAPI? | refuse | refused | pass | - | - | - | 3.4 s |
| 45 | How do I accept a file upload in a FastAPI endpoint? | refuse | refused | pass | - | - | - | 2.9 s |
| 46 | How do I load settings from environment variables with Pydantic BaseSettings? | refuse | refused | pass | - | - | - | 3.2 s |
| 47 | How do I customize how a Pydantic field is serialized with a field serializer? | refuse | refused | pass | - | - | - | 2.7 s |
| 48 | How do I define a discriminated union in Pydantic? | refuse | refused | pass | - | - | - | 2.9 s |
| 49 | How do I use monkeypatch to change an environment variable in a pytest test? | refuse | refused | pass | - | - | - | 3.4 s |
| 50 | How do I measure test coverage with pytest-cov? | refuse | refused | pass | - | - | - | 2.2 s |
| 51 | How do I run pytest tests in parallel with pytest-xdist? | refuse | refused | pass | - | - | - | 2.0 s |
| 52 | How do I create a virtual environment with uv venv? | refuse | refused | pass | - | - | - | 2.0 s |
| 53 | How do I pin the Python version of a project with uv python pin? | refuse | refused | pass | - | - | - | 3.6 s |

## Worst failures

No failing questions.
