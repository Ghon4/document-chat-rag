import hashlib
import re

DEFAULT_TARGET = 1000
DEFAULT_OVERLAP = 150

_BLANK_LINE = re.compile(r"\n\s*\n")


def content_hash(data: bytes) -> str:
    """Hex SHA-256 of a file's bytes, used to tell whether a file changed."""
    return hashlib.sha256(data).hexdigest()


def chunk_text(
    text: str,
    target: int = DEFAULT_TARGET,
    overlap: int = DEFAULT_OVERLAP,
) -> list[str]:
    """Split text into chunks of about `target` characters, on paragraph breaks.

    Paragraphs are packed together until the next one would not fit. A chunk
    after the first starts with up to `overlap` characters from the end of the
    chunk before it (whole words only), so a sentence cut at a boundary still
    shows up whole in one of the two. A paragraph longer than `target` is split
    at line or word boundaries first.
    """
    if target < 1:
        raise ValueError("target must be at least 1")
    if not 0 <= overlap < target:
        raise ValueError("overlap must be at least 0 and smaller than target")

    text = text.replace("\r\n", "\n").replace("\r", "\n")
    units: list[str] = []
    for paragraph in _BLANK_LINE.split(text):
        paragraph = paragraph.strip()
        if paragraph:
            units.extend(_split_long(paragraph, target))

    chunks: list[str] = []
    current = ""
    for unit in units:
        if current and len(current) + 2 + len(unit) > target:
            chunks.append(current)
            tail = _tail(current, overlap)
            current = f"{tail}\n\n{unit}" if tail else unit
        else:
            current = f"{current}\n\n{unit}" if current else unit
    if current:
        chunks.append(current)
    return chunks


def _split_long(paragraph: str, target: int) -> list[str]:
    pieces: list[str] = []
    while len(paragraph) > target:
        cut = paragraph.rfind("\n", 0, target)
        if cut <= 0:
            cut = paragraph.rfind(" ", 0, target)
        if cut <= 0:
            cut = target
        pieces.append(paragraph[:cut].strip())
        paragraph = paragraph[cut:].strip()
    if paragraph:
        pieces.append(paragraph)
    return pieces


def _tail(text: str, size: int) -> str:
    """The last `size` characters of text, without starting in the middle of a word."""
    if size == 0:
        return ""
    tail = text[-size:]
    cut_inside_word = len(text) > size and not text[-size - 1].isspace() and not tail[0].isspace()
    if cut_inside_word:
        parts = tail.split(None, 1)
        tail = parts[1] if len(parts) == 2 else ""
    return tail.strip()
