"""The commands the README tells people to run must match the real entry points."""

import importlib
import re
import shlex
import tomllib
from pathlib import Path

import pytest

from python_ai.cli import build_parser

ROOT = Path(__file__).resolve().parent.parent
CLI_PREFIX = "uv run python -m python_ai.cli "
SERVER_PREFIX = "uv run uvicorn "


def readme_commands() -> list[str]:
    """Every line inside a fenced bash block, joined where it continues with a backslash."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    commands: list[str] = []
    for block in re.findall(r"```bash\n(.*?)```", text, flags=re.DOTALL):
        commands.extend(re.sub(r"\\\n\s*", "", block).splitlines())
    return [line.strip() for line in commands if line.strip()]


def test_cli_commands_parse_with_the_real_parser() -> None:
    cli_lines = [line for line in readme_commands() if line.startswith(CLI_PREFIX)]
    assert cli_lines, "the README should document the CLI"

    parser = build_parser()
    for line in cli_lines:
        argv = shlex.split(line[len(CLI_PREFIX):])
        try:
            parser.parse_args(argv)
        except SystemExit:
            pytest.fail(f"README command does not match the CLI: {line}")


def test_every_cli_command_is_documented() -> None:
    documented = {
        shlex.split(line[len(CLI_PREFIX):])[0]
        for line in readme_commands()
        if line.startswith(CLI_PREFIX)
    }
    parser = build_parser()
    (subparsers,) = (
        action.choices for action in parser._actions if hasattr(action, "choices") and action.choices
    )
    assert set(subparsers) <= documented


def test_server_commands_point_at_a_real_app() -> None:
    server_lines = [line for line in readme_commands() if line.startswith(SERVER_PREFIX)]
    assert server_lines, "the README should document how to start the server"

    for line in server_lines:
        target = shlex.split(line[len(SERVER_PREFIX):])[0]
        module_name, _, attribute = target.partition(":")
        assert hasattr(importlib.import_module(module_name), attribute), line


def test_dockerfile_starts_the_same_app() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "python_ai.main:app" in dockerfile


def test_the_script_entry_point_exists() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for target in pyproject["project"]["scripts"].values():
        module_name, _, attribute = target.partition(":")
        assert callable(getattr(importlib.import_module(module_name), attribute))
