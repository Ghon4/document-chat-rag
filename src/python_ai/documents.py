"""Listing the files a user has ingested."""

from collections.abc import Callable

from python_ai.db import connect, load_db_settings
from python_ai.schemas import DocumentInfo
from python_ai.store import PgStore

# user -> that user's files with chunk counts, sorted by file name.
DocumentLister = Callable[[str], list[DocumentInfo]]


def list_from_database(user: str) -> list[DocumentInfo]:
    """Read the user's own files from the chunks table.

    The user is the owner filter of the query, so another owner's files cannot
    show up. The connection lives only for the call.
    """
    with connect(load_db_settings()) as conn:
        return PgStore(conn).list_documents(user)
