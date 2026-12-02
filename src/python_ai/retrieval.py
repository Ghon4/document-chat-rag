"""Finding the stored chunks that answer a question, for one user."""

from collections.abc import Callable

from python_ai.db import connect, load_db_settings
from python_ai.providers.gemini import GeminiProvider
from python_ai.search import Hit, search
from python_ai.settings import load_settings
from python_ai.store import PgStore

# (question, user, k) -> the user's k closest chunks, closest first.
Retriever = Callable[[str, str, int], list[Hit]]


def retrieve_from_database(question: str, user: str, k: int) -> list[Hit]:
    """Embed the question and look it up among the user's own chunks.

    The user is the owner filter of the query, so chunks that belong to anyone
    else cannot come back. Settings are read on every call, like the chat
    provider's, and the connection lives only for the call.
    """
    provider = GeminiProvider(load_settings())
    with connect(load_db_settings()) as conn:
        return search(PgStore(conn), provider.embed, question, k, owner=user)
