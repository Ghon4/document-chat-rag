from pathlib import Path

import pytest

from python_ai.cli import main


@pytest.mark.parametrize(
    "argv",
    [["migrate"], ["ingest"], ["search", "fixtures"]],
    ids=["migrate", "ingest", "search"],
)
def test_every_command_needs_database_url(
    argv: list[str],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(argv, env={}) == 1

    err = capsys.readouterr().err
    assert "DATABASE_URL" in err
    assert "Traceback" not in err


def test_missing_corpus_folder_is_reported_plainly(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    env = {"DATABASE_URL": "postgresql://user:password@db.example/app"}

    assert main(["ingest", "--corpus", str(tmp_path / "nope")], env=env) == 1

    err = capsys.readouterr().err
    assert "nope" in err
    assert "password" not in err


def test_an_unknown_command_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["frobnicate"], env={})

    assert caught.value.code == 2


def test_search_needs_a_query() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["search"], env={})

    assert caught.value.code == 2
