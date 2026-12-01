import os
from collections.abc import Mapping
from dataclasses import dataclass, field

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_TIMEOUT_SECONDS = 20.0


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(repr=False)
    base_url: str
    model: str
    timeout_seconds: float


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
        timeout_seconds=_parse_timeout(env.get("LLM_TIMEOUT_SECONDS")),
    )
