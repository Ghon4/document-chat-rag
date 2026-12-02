"""Test doubles for the agent's tools.

The real tool server is a child process that talks over stdio. These tests run
the very same server inside the test process instead, wired to a fake
retriever, so they stay offline and can see every call.
"""

from mcp.client.client import Client

from python_ai.mcp_server import build_server
from python_ai.retrieval import Retriever


class InProcessTools:
    """A tool client factory: one in-process server per run, built for that user and repo."""

    def __init__(self, retrieve: Retriever) -> None:
        self.retrieve = retrieve
        self.calls: list[tuple[str, str]] = []

    def __call__(self, user: str, repo: str) -> Client:
        self.calls.append((user, repo))
        return Client(build_server(user=user, repo=repo, retrieve=self.retrieve))
