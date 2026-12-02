from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from python_ai.chunking import DEFAULT_OVERLAP, DEFAULT_TARGET, chunk_text, content_hash
from python_ai.db import DEFAULT_OWNER

Embedder = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class SourceFile:
    name: str
    text: str
    hash: str


class Store(Protocol):
    def stored_hashes(self, owner: str) -> dict[str, str]:
        """File hash by source name, for every source the owner has chunks stored for."""

    def replace_source(
        self,
        owner: str,
        source: str,
        file_hash: str,
        chunks: Sequence[str],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        """Delete the owner's chunks of the source and store these in their place, in one step."""

    def remove_source(self, owner: str, source: str) -> None:
        """Delete every chunk of the source that belongs to the owner."""


@dataclass(frozen=True)
class Plan:
    added: list[str]
    changed: list[str]
    unchanged: list[str]
    removed: list[str]


@dataclass(frozen=True)
class IngestSummary:
    files_seen: int
    chunks_written: int
    files_skipped: int
    files_removed: int

    def lines(self) -> list[str]:
        return [
            f"files seen: {self.files_seen}",
            f"chunks written: {self.chunks_written}",
            f"files skipped (unchanged): {self.files_skipped}",
            f"files removed: {self.files_removed}",
        ]


def read_corpus(directory: Path) -> list[SourceFile]:
    """Read every Markdown file in the folder, sorted by name."""
    if not directory.is_dir():
        raise FileNotFoundError(f"Corpus folder not found: {directory}")
    files = []
    for path in sorted(directory.iterdir()):
        if path.is_file() and path.suffix.lower() == ".md":
            data = path.read_bytes()
            files.append(SourceFile(path.name, data.decode("utf-8"), content_hash(data)))
    return files


def plan_changes(current: Mapping[str, str], stored: Mapping[str, str]) -> Plan:
    """Compare file hashes on disk with the hashes in the database."""
    return Plan(
        added=sorted(name for name in current if name not in stored),
        changed=sorted(name for name in current if name in stored and current[name] != stored[name]),
        unchanged=sorted(name for name in current if stored.get(name) == current[name]),
        removed=sorted(name for name in stored if name not in current),
    )


def ingest(
    files: Sequence[SourceFile],
    store: Store,
    embed: Embedder,
    *,
    owner: str = DEFAULT_OWNER,
    target: int = DEFAULT_TARGET,
    overlap: int = DEFAULT_OVERLAP,
    progress: Callable[[str], None] | None = None,
) -> IngestSummary:
    """Bring the owner's chunks in the store in line with the files.

    Only this owner's chunks are read, replaced or removed; other owners' copies
    of the same file names are left alone.

    New and changed files are chunked, embedded and stored; unchanged files are
    left alone; sources whose file is gone are removed. A file's chunks are only
    replaced after all of its embeddings have arrived, so a failure leaves the
    old chunks in place. Files finished before a failure stay stored, and
    running again picks up from there.

    progress, if given, is called with one plain line per file: as soon as the
    file is skipped, removed or stored.
    """
    if not owner.strip():
        raise ValueError("the owner is empty")
    report = progress or (lambda line: None)
    by_name = {file.name: file for file in files}
    plan = plan_changes({file.name: file.hash for file in files}, store.stored_hashes(owner))

    for name in plan.unchanged:
        report(f"{name}: unchanged, skipped")

    for name in plan.removed:
        store.remove_source(owner, name)
        report(f"{name}: removed")

    chunks_written = 0
    for name in sorted(plan.added + plan.changed):
        file = by_name[name]
        chunks = chunk_text(file.text, target, overlap)
        vectors = embed(chunks) if chunks else []
        if len(vectors) != len(chunks):
            raise ValueError(f"expected {len(chunks)} embeddings for {name}, got {len(vectors)}")
        store.replace_source(owner, name, file.hash, chunks, vectors)
        chunks_written += len(chunks)
        noun = "chunk" if len(chunks) == 1 else "chunks"
        report(f"{name}: {len(chunks)} {noun} stored")

    return IngestSummary(
        files_seen=len(files),
        chunks_written=chunks_written,
        files_skipped=len(plan.unchanged),
        files_removed=len(plan.removed),
    )
