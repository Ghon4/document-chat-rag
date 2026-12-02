import os
from pathlib import Path

import pytest

from python_ai.settings import load_env_file, load_settings, read_env_file


def test_defaults_when_nothing_is_set() -> None:
    settings = load_settings()

    assert settings.api_key is None
    assert settings.base_url == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert settings.model == "gemini-3.1-flash-lite"
    assert settings.embedding_model == "gemini-embedding-001"
    assert settings.timeout_seconds == 20


def test_values_come_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "abc")
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "other-model")
    monkeypatch.setenv("LLM_EMBEDDING_MODEL", "other-embedder")
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "7.5")

    settings = load_settings()

    assert settings.api_key == "abc"
    assert settings.base_url == "https://example.test/v1"
    assert settings.model == "other-model"
    assert settings.embedding_model == "other-embedder"
    assert settings.timeout_seconds == 7.5


def test_blank_model_falls_back_to_the_default() -> None:
    assert load_settings({}).model == "gemini-3.1-flash-lite"
    assert load_settings({"LLM_MODEL": "  "}).model == "gemini-3.1-flash-lite"


def test_blank_embedding_model_falls_back_to_default() -> None:
    settings = load_settings({"LLM_EMBEDDING_MODEL": "  "})

    assert settings.embedding_model == "gemini-embedding-001"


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


def test_github_repo_is_unset_by_default() -> None:
    assert load_settings({}).github_repo is None


def test_github_repo_is_read_and_trimmed() -> None:
    assert load_settings({"GITHUB_REPO": "  mghon/python-ai "}).github_repo == "mghon/python-ai"


@pytest.mark.parametrize(
    "value",
    ["", "  ", "python-ai", "mghon/", "/python-ai", "a/b/c", "mghon / python-ai", "https://github.com/a/b"],
)
def test_a_github_repo_that_is_not_owner_slash_name_counts_as_unset(value: str) -> None:
    assert load_settings({"GITHUB_REPO": value}).github_repo is None


def test_github_repo_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_REPO", "mghon/python-ai")

    assert load_settings().github_repo == "mghon/python-ai"


def test_the_github_token_is_unset_by_default() -> None:
    assert load_settings({}).github_token is None


def test_the_github_token_is_read_and_trimmed() -> None:
    assert load_settings({"GITHUB_TOKEN": "  github_pat_abc \n"}).github_token == "github_pat_abc"


@pytest.mark.parametrize("value", ["", "   "])
def test_a_blank_github_token_counts_as_unset(value: str) -> None:
    assert load_settings({"GITHUB_TOKEN": value}).github_token is None


def test_the_github_token_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "github_pat_abc")

    assert load_settings().github_token == "github_pat_abc"


def test_repr_does_not_show_the_github_token() -> None:
    assert "github_pat_secret" not in repr(load_settings({"GITHUB_TOKEN": "github_pat_secret"}))


def test_the_agent_engine_is_the_graph_by_default() -> None:
    assert load_settings({}).agent_engine == "graph"


@pytest.mark.parametrize(
    ("value", "engine"),
    [("graph", "graph"), ("loop", "loop"), ("  LOOP ", "loop"), ("Graph", "graph")],
)
def test_the_agent_engine_is_read_trimmed_and_case_insensitive(value: str, engine: str) -> None:
    assert load_settings({"AGENT_ENGINE": value}).agent_engine == engine


@pytest.mark.parametrize("value", ["", "  ", "langchain", "hand-written", "1"])
def test_an_unknown_agent_engine_falls_back_to_the_graph(value: str) -> None:
    assert load_settings({"AGENT_ENGINE": value}).agent_engine == "graph"


def test_repr_does_not_show_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LLM_API_KEY", "super-secret-value")

    assert "super-secret-value" not in repr(load_settings())


# --- .env file -----------------------------------------------------------------


def test_env_file_is_parsed(tmp_path: Path) -> None:
    path = tmp_path / ".env"
    path.write_text(
        "# a comment\n"
        "\n"
        "PLAIN=one\n"
        "SPACED = two words \n"
        'QUOTED="three"\n'
        "SINGLE='four'\n"
        "export EXPORTED=five\n"
        "WITH_EQUALS=a=b\n"
        "not a setting\n",
        encoding="utf-8",
    )

    assert read_env_file(path) == {
        "PLAIN": "one",
        "SPACED": "two words",
        "QUOTED": "three",
        "SINGLE": "four",
        "EXPORTED": "five",
        "WITH_EQUALS": "a=b",
    }


def test_missing_env_file_reads_as_empty(tmp_path: Path) -> None:
    assert read_env_file(tmp_path / "nope.env") == {}


def test_load_env_file_does_not_override_the_environment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / ".env"
    path.write_text("FROM_FILE=file\nALREADY_SET=file\n", encoding="utf-8")
    monkeypatch.delenv("FROM_FILE", raising=False)
    monkeypatch.setenv("ALREADY_SET", "shell")

    load_env_file(path)

    assert os.environ["FROM_FILE"] == "file"
    assert os.environ["ALREADY_SET"] == "shell"
    monkeypatch.delenv("FROM_FILE")
