from pathlib import Path

import pytest

from python_ai.cli import build_parser, main
from python_ai.db import DEFAULT_OWNER


@pytest.mark.parametrize(
    "argv",
    [["migrate"], ["ingest"], ["search", "fixtures"], ["eval"]],
    ids=["migrate", "ingest", "search", "eval"],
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


def test_ingest_and_search_use_the_default_owner_unless_one_is_given() -> None:
    parser = build_parser()

    assert parser.parse_args(["ingest"]).owner == DEFAULT_OWNER
    assert parser.parse_args(["ingest", "--owner", "alice"]).owner == "alice"
    assert parser.parse_args(["search", "fixtures"]).owner == DEFAULT_OWNER
    assert parser.parse_args(["search", "fixtures", "--owner", "bob"]).owner == "bob"


@pytest.mark.parametrize("argv", [["ingest", "--owner", " "], ["search", "fixtures", "--owner", ""]])
def test_a_blank_owner_is_a_usage_error(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as caught:
        main(argv, env={})

    assert caught.value.code == 2


def test_search_needs_a_query() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["search"], env={})

    assert caught.value.code == 2


def test_eval_has_default_paths_and_a_pause() -> None:
    args = build_parser().parse_args(["eval"])

    assert args.golden == "evals/golden.json"
    assert args.report == "evals/report.md"
    assert args.corpus == "corpus"
    assert args.pause == 4.0


def test_eval_paths_and_pause_can_be_changed() -> None:
    args = build_parser().parse_args(
        ["eval", "--golden", "g.json", "--report", "r.md", "--corpus", "docs", "--pause", "0"],
    )

    assert (args.golden, args.report, args.corpus, args.pause) == ("g.json", "r.md", "docs", 0.0)


def test_a_negative_eval_pause_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["eval", "--pause", "-1"], env={})

    assert caught.value.code == 2


def test_a_bad_golden_file_is_reported_plainly_and_no_report_is_written(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    golden = tmp_path / "golden.json"
    golden.write_text("{ not json", encoding="utf-8")
    report = tmp_path / "report.md"
    env = {"DATABASE_URL": "postgresql://user:password@db.example/app", "LLM_API_KEY": "key"}

    code = main(
        ["eval", "--golden", str(golden), "--report", str(report), "--corpus", str(tmp_path)],
        env=env,
    )

    assert code == 1
    err = capsys.readouterr().err
    assert "not valid JSON" in err
    assert "Traceback" not in err
    assert not report.exists()
