"""Checks on a recorded question, before it reaches the model.

The app sends the clip as base64 in the JSON body, because every other call to
this API is JSON and a file upload would need another package on the server.
Everything here runs before the transcription call, so a clip that cannot be
used costs nothing and answers in the same shape as a question the documents do
not cover.
"""

import base64
import binascii
from dataclasses import dataclass

# A question is a sentence or two. Ten seconds is generous, and the cap keeps
# one clip well inside the free tier's per-minute budget.
MAX_CLIP_SECONDS = 10.0
# Below this there is nothing to hear, only the click of the button.
MIN_CLIP_SECONDS = 0.2
MAX_CLIP_BYTES = 2_000_000

WAV_MIME = "audio/wav"
_WAV_MIMES = frozenset({"audio/wav", "audio/x-wav", "audio/wave"})


class ClipError(ValueError):
    """The clip cannot be used. The message is written for the client."""


@dataclass(frozen=True)
class Clip:
    """A checked recording: its bytes, the format to send, and how long it is."""

    audio: bytes
    mime: str
    seconds: float


def read_clip(encoded: str, mime: str = WAV_MIME) -> Clip:
    """Decode and check a base64 WAV, or raise ClipError with a safe message."""
    kind = (mime or WAV_MIME).split(";")[0].strip().lower()
    if kind not in _WAV_MIMES:
        raise ClipError("Send the recording as a WAV file.")
    text = (encoded or "").strip()
    if not text:
        raise ClipError("The recording was empty.")
    try:
        audio = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise ClipError("The recording could not be read.") from None
    if not audio:
        raise ClipError("The recording was empty.")
    if len(audio) > MAX_CLIP_BYTES:
        raise ClipError("The recording is too long to send.")
    seconds = _wav_seconds(audio)
    if seconds < MIN_CLIP_SECONDS:
        raise ClipError("The recording was too short to hear.")
    if seconds > MAX_CLIP_SECONDS:
        raise ClipError(f"The recording is longer than {MAX_CLIP_SECONDS:.0f} seconds.")
    return Clip(audio=audio, mime=WAV_MIME, seconds=seconds)


def _wav_seconds(audio: bytes) -> float:
    """How many seconds of sound a WAV file holds, read from its own header."""
    if len(audio) < 44 or audio[:4] != b"RIFF" or audio[8:12] != b"WAVE":
        raise ClipError("Send the recording as a WAV file.")
    position = 12
    rate = channels = bits = 0
    data_size = 0
    while position + 8 <= len(audio):
        name = audio[position:position + 4]
        size = int.from_bytes(audio[position + 4:position + 8], "little")
        body = position + 8
        if name == b"fmt " and size >= 16 and body + 16 <= len(audio):
            channels = int.from_bytes(audio[body + 2:body + 4], "little")
            rate = int.from_bytes(audio[body + 4:body + 8], "little")
            bits = int.from_bytes(audio[body + 14:body + 16], "little")
        elif name == b"data":
            data_size = min(size, max(0, len(audio) - body))
            break
        position = body + size + (size & 1)
    if not rate or not channels or not bits:
        raise ClipError("The recording could not be read.")
    frame = channels * max(1, bits // 8)
    return data_size / (rate * frame)
