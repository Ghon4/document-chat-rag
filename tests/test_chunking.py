import pytest

from python_ai.chunking import (
    DEFAULT_OVERLAP,
    DEFAULT_TARGET,
    chunk_text,
    content_hash,
)


def words(prefix: str, count: int) -> str:
    """Space separated words, so tests can see where a cut landed."""
    return " ".join(f"{prefix}{i:02d}" for i in range(count))


def test_defaults_match_the_agreed_sizes() -> None:
    assert DEFAULT_TARGET == 1000
    assert DEFAULT_OVERLAP == 150


# --- chunking ------------------------------------------------------------------


@pytest.mark.parametrize("text", ["", "   ", "\n\n\n", " \n \n\t\n"])
def test_empty_or_blank_text_has_no_chunks(text: str) -> None:
    assert chunk_text(text) == []


def test_short_text_is_one_chunk() -> None:
    assert chunk_text("One paragraph.\n\nAnother one.") == ["One paragraph.\n\nAnother one."]


def test_paragraphs_are_packed_up_to_the_target() -> None:
    paragraphs = [words(letter, 8) for letter in "abcd"]  # 31 characters each
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, target=70, overlap=0)

    assert chunks == [
        paragraphs[0] + "\n\n" + paragraphs[1],
        paragraphs[2] + "\n\n" + paragraphs[3],
    ]


def test_chunks_split_on_paragraph_boundaries() -> None:
    paragraphs = [words(letter, 10) for letter in "abc"]  # 39 characters each
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, target=50, overlap=0)

    assert chunks == paragraphs


def test_next_chunk_starts_with_the_end_of_the_previous_one() -> None:
    paragraphs = [words(letter, 10) for letter in "abc"]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, target=50, overlap=20)

    assert len(chunks) == 3
    for before, after in zip(chunks, chunks[1:]):
        shared, _, _rest = after.partition("\n\n")
        assert shared
        assert len(shared) <= 20
        assert before.endswith(shared)
    # The overlap is whole words, not a word cut in half.
    shared_words = chunks[1].partition("\n\n")[0].split()
    assert shared_words == paragraphs[0].split()[-len(shared_words):]


def test_overlap_never_cuts_a_word_in_half() -> None:
    first = "x" * 5 + " " + "y" * 30
    text = first + "\n\n" + "z" * 30

    chunks = chunk_text(text, target=40, overlap=10)

    assert chunks[0] == first
    # The last 10 characters are inside the long word, so no overlap is taken.
    assert chunks[1] == "z" * 30


def test_short_last_chunk_is_kept() -> None:
    long_one = words("p", 30)  # 119 characters
    long_two = words("q", 30)
    text = "\n\n".join([long_one, long_two, "The end."])

    chunks = chunk_text(text, target=130, overlap=20)

    assert len(chunks) == 3
    assert chunks[-1].endswith("The end.")
    assert len(chunks[-1]) < 60


def test_paragraph_longer_than_the_target_is_split_at_word_boundaries() -> None:
    text = words("w", 60)  # 239 characters, no blank lines

    chunks = chunk_text(text, target=100, overlap=0)

    assert len(chunks) == 3
    assert all(len(chunk) <= 100 for chunk in chunks)
    assert " ".join(chunks) == text


def test_word_longer_than_the_target_is_cut_hard() -> None:
    chunks = chunk_text("a" * 250, target=100, overlap=0)

    assert chunks == ["a" * 100, "a" * 100, "a" * 50]


def test_windows_line_endings_are_treated_like_unix_ones() -> None:
    unix = "first paragraph\n\nsecond paragraph"
    windows = "first paragraph\r\n\r\nsecond paragraph"

    assert chunk_text(windows, target=20, overlap=0) == chunk_text(unix, target=20, overlap=0)


def test_no_text_is_lost_and_no_chunk_is_empty() -> None:
    paragraphs = [words(chr(ord("a") + i), 12) for i in range(10)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, target=120, overlap=30)

    assert all(chunk.strip() for chunk in chunks)
    joined = "\n\n".join(chunks)
    for paragraph in paragraphs:
        assert paragraph in joined


def test_chunks_stay_near_the_target() -> None:
    paragraphs = [words(chr(ord("a") + i), 20) for i in range(10)]
    text = "\n\n".join(paragraphs)

    chunks = chunk_text(text, target=300, overlap=50)

    # A chunk may run over by the overlap it starts with, but not by more.
    assert all(len(chunk) <= 300 + 50 + 2 for chunk in chunks)


@pytest.mark.parametrize(
    ("target", "overlap"),
    [(0, 0), (-5, 0), (100, -1), (100, 100), (100, 150)],
)
def test_bad_sizes_are_rejected(target: int, overlap: int) -> None:
    with pytest.raises(ValueError):
        chunk_text("some text", target=target, overlap=overlap)


# --- hashing -------------------------------------------------------------------


def test_same_content_gives_the_same_hash() -> None:
    assert content_hash(b"hello") == content_hash(b"hello")


def test_different_content_gives_a_different_hash() -> None:
    assert content_hash(b"hello") != content_hash(b"hello!")


def test_hash_is_a_hex_digest() -> None:
    digest = content_hash(b"hello")

    assert len(digest) == 64
    int(digest, 16)
