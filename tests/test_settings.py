import pytest

from python_ai.settings import load_settings


def test_defaults_when_nothing_is_set() -> None:
    settings = load_settings()

    assert settings.api_key is None
    assert settings.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert settings.model == "gemini-3.1-flash-lite"
    assert settings.timeout_seconds == 20


def test_values_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "abc")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "other-model")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "7.5")

    settings = load_settings()

    assert settings.api_key == "abc"
    assert settings.base_url == "https://example.test/v1"
    assert settings.model == "other-model"
    assert settings.timeout_seconds == 7.5


def test_blank_key_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "   ")

    assert load_settings().api_key is None


@pytest.mark.parametrize("value", ["abc", "0", "-3", ""])
def test_bad_timeout_falls_back_to_default(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", value)

    assert load_settings().timeout_seconds == 20


def test_repr_does_not_show_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "super-secret-value")

    assert "super-secret-value" not in repr(load_settings())
