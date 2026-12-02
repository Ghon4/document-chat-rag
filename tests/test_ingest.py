import json
from collections.abc import Callable, Sequence
from pathlib import Path

import httpx
import pytest

from python_ai.chunking import chunk_text, content_hash
from python_ai.db import DEFAULT_OWNER
from python_ai.ingest import (
    IngestSummary,
    SourceFile,
    ingest,
    plan_changes,
    read_corpus,
)
from python_ai.providers.gemini import EMBED_PAUSE_SECONDS, GeminiProvider
from python_ai.settings import Settings

# --- helpers -------------------------------------------------------------------


def paragraphs(label: str, count: int) -> str:
    """Text that comes out as `count` chunks when the target is 60 characters."""
    return "\n\n".join(f"{label} paragraph {i} " + "word " * 8 for i in range(count))


def source(name: str, text: str) -> SourceFile:
    return SourceFile(name=name, text=text, hash=content_hash(text.encode("utf-8")))


class FakeStore:
    """In-memory stand-in for the chunks table."""

    def __init__(self) -> None:
        self.rows: dict[str, tuple[str, list[str], list[list[float]]]] = {}
        self.calls: list[tuple[str, str]] = []
        # Every owner any method was called with.
        self.owners: list[str] = []

    def stored_hashes(self, owner: str) -> dict[str, str]:
        self.owners.append(owner)
        # Like the real table: a source with no chunks has no rows, so no hash.
        return {name: row[0] for name, row in self.rows.items() if row[1]}

    def replace_source(
        self,
        owner: str,
        source: str,
        file_hash: str,
        chunks: Sequence[str],
        vectors: Sequence[Sequence[float]],
    ) -> None:
        self.owners.append(owner)
        self.calls.append(("replace", source))
        self.rows[source] = (file_hash, list(chunks), [list(v) for v in vectors])

    def remove_source(self, owner: str, source: str) -> None:
        self.owners.append(owner)
        self.calls.append(("remove", source))
        self.rows.pop(source, None)


class FakeEmbedder:
    def __init__(self, *, fail_on: str | None = None) -> None:
        self.calls: list[list[str]] = []
        self.fail_on = fail_on

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        if self.fail_on is not None and any(self.fail_on in text for text in texts):
            raise RuntimeError("embedding failed")
        return [[float(len(text)), 1.0] for text in texts]


def run(
    files: list[SourceFile],
    store: FakeStore,
    embedder: FakeEmbedder | None = None,
    progress: Callable[[str], None] | None = None,
) -> IngestSummary:
    return ingest(
        files,
        store,
        embedder or FakeEmbedder(),
        target=60,
        overlap=10,
        progress=progress,
    )


# --- change detection ----------------------------------------------------------


def test_everything_is_new_when_nothing_is_stored() -> None:
    plan = plan_changes({"a.md": "h1", "b.md": "h2"}, {})

    assert plan.added == ["a.md", "b.md"]
    assert plan.changed == []
    assert plan.unchanged == []
    assert plan.removed == []


def test_same_hash_means_unchanged() -> None:
    plan = plan_changes({"a.md": "h1"}, {"a.md": "h1"})

    assert plan.unchanged == ["a.md"]
    assert plan.added == plan.changed == plan.removed == []


def test_different_hash_means_changed() -> None:
    plan = plan_changes({"a.md": "new"}, {"a.md": "old"})

    assert plan.changed == ["a.md"]
    assert plan.added == plan.unchanged == plan.removed == []


def test_stored_file_that_is_gone_is_removed() -> None:
    plan = plan_changes({"a.md": "h1"}, {"a.md": "h1", "gone.md": "h9"})

    assert plan.removed == ["gone.md"]
    assert plan.unchanged == ["a.md"]


def test_every_kind_at_once_and_sorted() -> None:
    plan = plan_changes(
        {"d.md": "1", "c.md": "2", "b.md": "3", "a.md": "4"},
        {"a.md": "4", "b.md": "old", "z.md": "9", "y.md": "9"},
    )

    assert plan.added == ["c.md", "d.md"]
    assert plan.changed == ["b.md"]
    assert plan.unchanged == ["a.md"]
    assert plan.removed == ["y.md", "z.md"]


# --- reading the corpus --------------------------------------------------------


def test_read_corpus_returns_markdown_files_sorted_with_hashes(tmp_path: Path) -> None:
    (tmp_path / "b.md").write_bytes("Second é\n".encode("utf-8"))
    (tmp_path / "a.md").write_bytes(b"First\n")
    (tmp_path / "notes.txt").write_text("not markdown")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "c.md").write_text("nested")

    files = read_corpus(tmp_path)

    assert [f.name for f in files] == ["a.md", "b.md"]
    assert files[1].text == "Second é\n"
    assert files[0].hash == content_hash(b"First\n")
    assert files[1].hash == content_hash("Second é\n".encode("utf-8"))


def test_read_corpus_fails_clearly_when_the_folder_is_missing(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError) as caught:
        read_corpus(tmp_path / "nope")

    assert "nope" in str(caught.value)


# --- ingest --------------------------------------------------------------------


def test_new_files_are_chunked_embedded_and_stored() -> None:
    text = paragraphs("alpha", 3)
    store = FakeStore()
    embedder = FakeEmbedder()

    summary = run([source("a.md", text)], store, embedder)

    expected_chunks = chunk_text(text, target=60, overlap=10)
    assert len(expected_chunks) > 1
    file_hash, chunks, vectors = store.rows["a.md"]
    assert file_hash == content_hash(text.encode("utf-8"))
    assert chunks == expected_chunks
    assert vectors == [[float(len(chunk)), 1.0] for chunk in expected_chunks]
    assert embedder.calls == [expected_chunks]
    assert summary == IngestSummary(
        files_seen=1,
        chunks_written=len(expected_chunks),
        files_skipped=0,
        files_removed=0,
    )


def test_running_again_skips_unchanged_files_without_embedding() -> None:
    files = [source("a.md", paragraphs("alpha", 3)), source("b.md", paragraphs("beta", 2))]
    store = FakeStore()
    run(files, store)
    embedder = FakeEmbedder()
    store.calls.clear()

    summary = run(files, store, embedder)

    assert embedder.calls == []
    assert store.calls == []
    assert summary == IngestSummary(
        files_seen=2,
        chunks_written=0,
        files_skipped=2,
        files_removed=0,
    )


def test_changed_file_has_its_chunks_replaced() -> None:
    store = FakeStore()
    run([source("a.md", paragraphs("alpha", 4))], store)
    new_text = paragraphs("rewritten", 2)

    summary = run([source("a.md", new_text)], store)

    _, chunks, _ = store.rows["a.md"]
    assert chunks == chunk_text(new_text, target=60, overlap=10)
    assert all("alpha" not in chunk for chunk in chunks)
    assert summary.chunks_written == len(chunks)
    assert summary.files_skipped == 0


def test_only_changed_files_are_embedded_again() -> None:
    keep = source("keep.md", paragraphs("keep", 2))
    store = FakeStore()
    run([keep, source("edit.md", paragraphs("before", 2))], store)
    embedder = FakeEmbedder()

    summary = run([keep, source("edit.md", paragraphs("after", 2))], store, embedder)

    assert len(embedder.calls) == 1
    assert all("after" in text for text in embedder.calls[0])
    assert summary.files_skipped == 1
    assert summary.files_seen == 2


def test_deleted_file_has_its_chunks_removed() -> None:
    keep = source("keep.md", paragraphs("keep", 2))
    store = FakeStore()
    run([keep, source("gone.md", paragraphs("gone", 2))], store)

    summary = run([keep], store)

    assert "gone.md" not in store.rows
    assert "keep.md" in store.rows
    assert summary == IngestSummary(
        files_seen=1,
        chunks_written=0,
        files_skipped=1,
        files_removed=1,
    )


def test_summary_counts_a_mixed_run() -> None:
    store = FakeStore()
    run(
        [
            source("same.md", paragraphs("same", 2)),
            source("edit.md", paragraphs("old", 2)),
            source("gone.md", paragraphs("gone", 3)),
        ],
        store,
    )
    new_text = paragraphs("new", 3)
    edited_text = paragraphs("edited", 1)

    summary = run(
        [
            source("same.md", paragraphs("same", 2)),
            source("edit.md", edited_text),
            source("fresh.md", new_text),
        ],
        store,
    )

    written = len(chunk_text(edited_text, 60, 10)) + len(chunk_text(new_text, 60, 10))
    assert summary == IngestSummary(
        files_seen=3,
        chunks_written=written,
        files_skipped=1,
        files_removed=1,
    )


def test_empty_file_writes_no_chunks_and_needs_no_embedding() -> None:
    store = FakeStore()
    embedder = FakeEmbedder()

    summary = run([source("empty.md", "  \n\n")], store, embedder)

    assert embedder.calls == []
    assert store.rows["empty.md"][1] == []
    assert summary == IngestSummary(
        files_seen=1,
        chunks_written=0,
        files_skipped=0,
        files_removed=0,
    )


def test_file_emptied_later_loses_its_old_chunks() -> None:
    store = FakeStore()
    run([source("a.md", paragraphs("alpha", 3))], store)

    run([source("a.md", "")], store)

    assert store.rows["a.md"][1] == []


def test_a_failed_embedding_leaves_the_stored_chunks_alone() -> None:
    store = FakeStore()
    old_text = paragraphs("alpha", 2)
    run([source("a.md", old_text)], store)
    before = store.rows["a.md"]

    with pytest.raises(RuntimeError):
        run([source("a.md", paragraphs("breaks", 2))], store, FakeEmbedder(fail_on="breaks"))

    assert store.rows["a.md"] == before


def test_files_stored_before_a_failure_are_kept_so_a_rerun_resumes() -> None:
    first = source("a.md", paragraphs("alpha", 2))
    second = source("b.md", paragraphs("breaks", 2))
    store = FakeStore()

    with pytest.raises(RuntimeError):
        run([first, second], store, FakeEmbedder(fail_on="breaks"))
    assert "a.md" in store.rows
    assert "b.md" not in store.rows

    embedder = FakeEmbedder()
    summary = run([first, second], store, embedder)

    assert summary.files_skipped == 1
    assert len(embedder.calls) == 1
    assert "b.md" in store.rows


# --- owner ---------------------------------------------------------------------


def test_the_default_owner_is_public() -> None:
    assert DEFAULT_OWNER == "public"


def test_every_store_call_uses_the_default_owner_unless_one_is_given() -> None:
    store = FakeStore()
    run([source("a.md", paragraphs("alpha", 2)), source("gone.md", paragraphs("gone", 2))], store)
    store.owners.clear()

    run([source("a.md", paragraphs("changed", 2))], store)

    assert set(store.owners) == {DEFAULT_OWNER}
    assert len(store.owners) == 3  # stored_hashes, remove gone.md, replace a.md


def test_a_given_owner_reaches_every_store_call() -> None:
    store = FakeStore()
    run([source("gone.md", paragraphs("gone", 2))], store)
    store.owners.clear()

    ingest(
        [source("a.md", paragraphs("alpha", 2))],
        store,
        FakeEmbedder(),
        owner="alice",
        target=60,
        overlap=10,
    )

    assert set(store.owners) == {"alice"}
    assert len(store.owners) == 3  # stored_hashes, remove gone.md, replace a.md


@pytest.mark.parametrize("owner", ["", "  "])
def test_a_blank_owner_is_rejected_before_anything_is_stored(owner: str) -> None:
    store = FakeStore()

    with pytest.raises(ValueError):
        ingest([source("a.md", "text")], store, FakeEmbedder(), owner=owner)

    assert store.calls == []
    assert store.owners == []


def test_summary_is_printed_as_four_plain_lines() -> None:
    summary = IngestSummary(files_seen=8, chunks_written=240, files_skipped=5, files_removed=1)

    assert summary.lines() == [
        "files seen: 8",
        "chunks written: 240",
        "files skipped (unchanged): 5",
        "files removed: 1",
    ]


# --- progress ------------------------------------------------------------------


def test_one_progress_line_is_printed_per_file() -> None:
    keep = source("keep.md", paragraphs("keep", 2))
    store = FakeStore()
    run([keep, source("gone.md", paragraphs("gone", 2))], store)
    new_text = paragraphs("fresh", 3)
    lines: list[str] = []

    run([keep, source("new.md", new_text), source("one.md", "A single short line.")], store, progress=lines.append)

    count = len(chunk_text(new_text, 60, 10))
    assert lines == [
        "keep.md: unchanged, skipped",
        "gone.md: removed",
        f"new.md: {count} chunks stored",
        "one.md: 1 chunk stored",
    ]


def test_progress_appears_as_each_file_finishes_not_at_the_end() -> None:
    store = FakeStore()
    seen: list[tuple[str, bool]] = []

    def progress(line: str) -> None:
        seen.append((line, "a.md" in store.rows and "b.md" not in store.rows))

    run([source("a.md", paragraphs("alpha", 2)), source("b.md", paragraphs("beta", 2))], store, progress=progress)

    assert seen[0][0].startswith("a.md:")
    assert seen[0][1] is True  # a.md was already stored when its line was printed
    assert seen[1][0].startswith("b.md:")


def test_no_progress_line_for_a_file_whose_embedding_failed() -> None:
    lines: list[str] = []

    with pytest.raises(RuntimeError):
        run(
            [source("a.md", paragraphs("alpha", 2)), source("b.md", paragraphs("breaks", 2))],
            FakeStore(),
            FakeEmbedder(fail_on="breaks"),
            progress=lines.append,
        )

    assert len(lines) == 1
    assert lines[0].startswith("a.md:")


def test_a_rerun_after_a_stop_only_reports_the_rest() -> None:
    first = source("a.md", paragraphs("alpha", 2))
    second = source("b.md", paragraphs("breaks", 2))
    store = FakeStore()
    with pytest.raises(RuntimeError):
        run([first, second], store, FakeEmbedder(fail_on="breaks"))
    lines: list[str] = []

    summary = run([first, second], store, progress=lines.append)

    assert lines[0] == "a.md: unchanged, skipped"
    assert lines[1].startswith("b.md:") and lines[1].endswith("stored")
    assert summary.files_skipped == 1
    assert summary.files_seen == 2


# --- pause between embedding calls ---------------------------------------------

SETTINGS = Settings(
    api_key="test-key",
    base_url="https://llm.example/v1",
    model="chat-model",
    embedding_model="embedding-model",
    timeout_seconds=5.0,
)


def provider_with_sleeps() -> tuple[GeminiProvider, list[float], list[int]]:
    sleeps: list[float] = []
    batch_sizes: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        texts = json.loads(request.content)["input"]
        batch_sizes.append(len(texts))
        data = [{"index": i, "embedding": [1.0, 0.5]} for i in range(len(texts))]
        return httpx.Response(200, json={"data": data})

    provider = GeminiProvider(
        SETTINGS,
        transport=httpx.MockTransport(handler),
        sleep=sleeps.append,
        jitter=lambda: 0.0,
    )
    return provider, sleeps, batch_sizes


def test_ingest_pauses_between_embedding_calls_across_files() -> None:
    provider, sleeps, batch_sizes = provider_with_sleeps()
    files = [source("a.md", paragraphs("alpha", 2)), source("b.md", paragraphs("beta", 2))]

    summary = ingest(
        files,
        FakeStore(),
        provider.paced_embedder(EMBED_PAUSE_SECONDS),
        target=60,
        overlap=10,
    )

    assert batch_sizes == [2, 2]  # one request per file
    assert sleeps == [EMBED_PAUSE_SECONDS]  # between them, not before the first
    assert summary.files_seen == 2


def test_the_same_embedder_without_pacing_does_not_pause() -> None:
    provider, sleeps, batch_sizes = provider_with_sleeps()
    files = [source("a.md", paragraphs("alpha", 2)), source("b.md", paragraphs("beta", 2))]

    ingest(files, FakeStore(), provider.embed, target=60, overlap=10)

    assert len(batch_sizes) == 2
    assert sleeps == []
