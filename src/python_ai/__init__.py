"""The document chat and its bounded agent.

Importing a submodule stays cheap on purpose. The agent's tool server runs as a
child process for every run, and it imports this package; it should not pay for
FastAPI, LangGraph or the Sentry SDK just to answer one search. So the app is
resolved on first use instead of at import time.
"""

__all__ = ["app"]


def __getattr__(name: str):
    if name == "app":
        from python_ai.main import app

        return app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
