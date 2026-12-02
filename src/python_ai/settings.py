import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(repr=False)
    base_url: str
    model: str
    timeout_seconds: float
    embedding_model: str = DEFAULT_EMBEDDING_MODEL


def _parse_timeout(raw: str | None) -> float:
    if raw is None:
        return DEFAULT_TIMEOUT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TIMEOUT_SECONDS
    return value if value > 0 else DEFAULT_TIMEOUT_SECONDS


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
