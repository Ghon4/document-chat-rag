import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_TIMEOUT_SECONDS = 20.0
# The native Gemini endpoint, which is where speech output lives. The chat and
# transcription calls use the OpenAI-compatible base URL above.
DEFAULT_TTS_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_TTS_MODEL = "gemini-2.5-flash-preview-tts"
DEFAULT_TTS_VOICE = "Kore"

# Which implementation runs POST /agent/propose: the LangGraph graph or the hand-written loop.
AgentEngine = Literal["graph", "loop"]
DEFAULT_AGENT_ENGINE: AgentEngine = "graph"

# GitHub's own rule for names: letters, digits, dot, dash, underscore.
_REPO_PATTERN = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(repr=False)
    base_url: str
    model: str
    timeout_seconds: float
    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    # The one repository the agent may propose an issue for, as "owner/name".
    github_repo: str | None = None
    # A fine-grained token with issues:write on that one repository. Only the
    # GitHub client reads it, and it never appears in a repr, log or message.
    github_token: str | None = field(default=None, repr=False)
    agent_engine: AgentEngine = DEFAULT_AGENT_ENGINE
    # Speech out: same key, its own endpoint and model.
    tts_base_url: str = DEFAULT_TTS_BASE_URL
    tts_model: str = DEFAULT_TTS_MODEL
    tts_voice: str = DEFAULT_TTS_VOICE


def _parse_engine(raw: str | None) -> AgentEngine:
    """"loop" or "graph", ignoring case and spaces. Anything else is the default."""
    value = (raw or "").strip().lower()
    if value == "loop":
        return "loop"
    if value == "graph":
        return "graph"
    return DEFAULT_AGENT_ENGINE


def _parse_timeout(raw: str | None) -> float:
    if raw is None:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


def _parse_repo(raw: str | None) -> str | None:
    """A well-formed owner/name, or None when unset or malformed."""
    value = (raw or "").strip()
    return value if _REPO_PATTERN.fullmatch(value) else None


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """Read LLM settings from the environment (or the mapping passed in)."""
    env = os.environ if env is None else env
    api_key = (env.get("LLM_API_KEY") or "").strip() or None
    return Settings(
        api_key=api_key,
        base_url=(env.get("LLM_BASE_URL") or "").strip() or DEFAULT_BASE_URL,
        model=(env.get("LLM_MODEL") or "").strip() or DEFAULT_MODEL,
        embedding_model=(
            (env.get("LLM_EMBEDDING_MODEL") or "").strip() or DEFAULT_EMBEDDING_MODEL
        ),
        timeout_seconds=_parse_timeout(env.get("LLM_TIMEOUT_SECONDS")),
        github_repo=_parse_repo(env.get("GITHUB_REPO")),
        github_token=(env.get("GITHUB_TOKEN") or "").strip() or None,
        agent_engine=_parse_engine(env.get("AGENT_ENGINE")),
        tts_base_url=(env.get("TTS_BASE_URL") or "").strip() or DEFAULT_TTS_BASE_URL,
        tts_model=(env.get("TTS_MODEL") or "").strip() or DEFAULT_TTS_MODEL,
        tts_voice=(env.get("TTS_VOICE") or "").strip() or DEFAULT_TTS_VOICE,
    )


def read_env_file(path: Path) -> dict[str, str]:
    """Parse a simple KEY=VALUE file. A missing file reads as empty."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    values: dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        name, separator, value = line.partition("=")
        name = name.strip()
        if not separator or not name:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[name] = value
    return values


def load_env_file(path: Path) -> None:
    """Copy the file's values into os.environ, without overriding what is already set."""
    for name, value in read_env_file(path).items():
        os.environ.setdefault(name, value)
