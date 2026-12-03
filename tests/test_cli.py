import json
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Any

import pytest

from fakes import FakeProvider
from python_ai.ask import refusal
from python_ai.cli import build_ask, build_parser, main
from python_ai.db import DEFAULT_OWNER
from python_ai.evals import GoldenQuestion, Outcome, load_results
from python_ai.llm import ProviderNotConfigured
from python_ai.schemas import AskResponse, Citation
from python_ai.search import Hit


@pytest.mark.parametrize(
    "argv",
    [["migrate"], ["ingest"], ["search", "fixtures"], ["eval"], ["eval", "--check"]],
    ids=["migrate", "ingest", "search", "eval", "eval check"],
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


# --- eval: results file and the regression gate --------------------------------

SOURCE = "pytest-fixtures.md"
ANSWER = "A fixture is a function that provides test data."
CHUNK = "A fixture is a function that provides test data to a test."
KINDS = {"direct": 20, "multi-part": 12, "near-miss": 12, "off-topic": 9}


def golden_entries(extra: Sequence[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for kind, count in KINDS.items():
        for n in range(count):
            answerable = kind in ("direct", "multi-part")
            item: dict[str, Any] = {
                "question": f"A {kind} question number {n}?",
                "user": "public",
                "kind": kind,
                "expect": "answer" if answerable else "refuse",
            }
            if answerable:
                item["source"] = SOURCE
            items.append(item)
    return items + list(extra)


class EvalSetup:
    """A throwaway project folder: a corpus with one file and a golden set."""

    def __init__(self, tmp_path: Path) -> None:
        self.corpus = tmp_path / "corpus"
        self.corpus.mkdir()
        (self.corpus / SOURCE).write_text("# Fixtures\n", encoding="utf-8")
        self.golden = tmp_path / "golden.json"
        self.golden.write_text(json.dumps({"questions": golden_entries()}), encoding="utf-8")
        self.report = tmp_path / "out" / "report.md"
        self.results = tmp_path / "out" / "results.json"
        self.env = {"DATABASE_URL": "postgresql://user:password@db.example/app", "LLM_MODEL": "test-model"}
        self.calls: list[tuple[int, float]] = []

    def argv(self, *extra: str) -> list[str]:
        return [
            "eval",
            "--golden", str(self.golden),
            "--report", str(self.report),
            "--results", str(self.results),
            "--corpus", str(self.corpus),
            "--pause", "0",
            *extra,
        ]  # fmt: skip

    def runner(self, wrong: Collection[str] = ()) -> Callable[[Sequence[GoldenQuestion], float], list[Outcome]]:
        """A stand-in for the live run: right on every question except the ones named in wrong."""

        def run(questions: Sequence[GoldenQuestion], pause: float) -> list[Outcome]:
            self.calls.append((len(questions), pause))
            outcomes = []
            for asked in questions:
                gets_it_right = asked.question not in wrong
                should_answer = asked.expect == "answer"
                response: AskResponse
                if should_answer == gets_it_right:
                    response = AskResponse(
                        answer=ANSWER,
                        sources=[Citation(source=SOURCE, chunk_index=0, distance=0.3, content=CHUNK)],
                        grounded=True,
                    )
                else:
                    response = refusal()
                outcomes.append(Outcome(asked, response, None, 1.0))
            return outcomes

        return run

    def run(self, *extra: str, wrong: Collection[str] = ()) -> int:
        return main(self.argv(*extra), env=self.env, runner=self.runner(wrong))


@pytest.fixture
def setup(tmp_path: Path) -> EvalSetup:
    return EvalSetup(tmp_path)


FIRST = "A direct question number 0?"
SECOND = "A multi-part question number 0?"


def test_eval_has_a_results_path_and_a_check_flag_that_is_off_by_default() -> None:
    args = build_parser().parse_args(["eval"])

    assert args.results == "evals/results.json"
    assert args.check is False
    assert build_parser().parse_args(["eval", "--check", "--results", "r.json"]).check is True


def test_a_first_run_writes_the_results_and_the_report(setup: EvalSetup, capsys: pytest.CaptureFixture[str]) -> None:
    assert setup.run() == 0

    results = load_results(setup.results)
    assert results.model == "test-model"
    assert results.totals.questions == 53
    assert results.totals.passed == 53
    assert list(results.by_kind) == ["direct", "multi-part", "near-miss", "off-topic"]
    report = setup.report.read_text(encoding="utf-8")
    assert "No previous results to compare against." in report
    assert "## By kind" in report
    out = capsys.readouterr().out
    assert "results written to" in out
    assert "report written to" in out
    assert setup.calls == [(53, 0.0)]


def test_a_later_run_is_compared_with_the_results_on_disk_and_replaces_them(setup: EvalSetup) -> None:
    setup.run()

    code = setup.run(wrong={FIRST})

    assert code == 0  # without --check a regression is reported, not enforced
    report = setup.report.read_text(encoding="utf-8")
    assert "New failures: 1" in report
    assert f"- #1 {FIRST}" in report
    assert load_results(setup.results).totals.passed == 52


def test_check_passes_when_nothing_that_passed_now_fails(setup: EvalSetup, capsys: pytest.CaptureFixture[str]) -> None:
    setup.run()

    assert setup.run("--check") == 0

    captured = capsys.readouterr()
    assert "regression check passed" in captured.out
    assert "error" not in captured.err


def test_check_fails_with_exit_code_1_and_names_the_question_that_regressed(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup.run()
    capsys.readouterr()

    assert setup.run("--check", wrong={FIRST, SECOND}) == 1

    captured = capsys.readouterr()
    assert FIRST in captured.out
    assert SECOND in captured.out
    assert "regression check failed: 2 questions" in captured.err
    assert "Traceback" not in captured.err


def test_check_does_not_overwrite_the_results_or_write_the_report(setup: EvalSetup) -> None:
    setup.run()
    results_before = setup.results.read_text(encoding="utf-8")
    setup.report.unlink()

    assert setup.run("--check", wrong={FIRST}) == 1
    assert setup.results.read_text(encoding="utf-8") == results_before
    assert not setup.report.exists()

    # A second check still fails: the baseline did not move to the failing run.
    assert setup.run("--check", wrong={FIRST}) == 1
    assert setup.run("--check") == 0
    assert not setup.report.exists()


def test_check_ignores_questions_that_failed_before_and_now_pass(setup: EvalSetup) -> None:
    setup.run(wrong={FIRST})

    assert setup.run("--check") == 0


def test_check_ignores_questions_that_failed_before_and_still_fail(setup: EvalSetup) -> None:
    setup.run(wrong={FIRST})

    assert setup.run("--check", wrong={FIRST}) == 0


def test_check_ignores_a_new_question_that_fails(setup: EvalSetup) -> None:
    setup.run()
    new = {"question": "A brand new question that is hard?", "user": "public", "kind": "direct", "expect": "answer", "source": SOURCE}
    setup.golden.write_text(json.dumps({"questions": golden_entries([new])}), encoding="utf-8")

    assert setup.run("--check", wrong={new["question"]}) == 0


def test_check_without_committed_results_stops_before_any_model_call(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert setup.run("--check") == 1

    err = capsys.readouterr().err
    assert "results.json" in err
    assert "without --check" in err
    assert setup.calls == []


def test_check_with_unreadable_results_stops_before_any_model_call(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup.results.parent.mkdir(parents=True)
    setup.results.write_text("{ not json", encoding="utf-8")

    assert setup.run("--check") == 1

    assert "not valid JSON" in capsys.readouterr().err
    assert setup.calls == []
    assert setup.results.read_text(encoding="utf-8") == "{ not json"


def test_a_plain_run_over_unreadable_results_warns_and_writes_fresh_ones(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup.results.parent.mkdir(parents=True)
    setup.results.write_text("{ not json", encoding="utf-8")

    assert setup.run() == 0

    assert "warning" in capsys.readouterr().err
    assert load_results(setup.results).totals.questions == 53
    assert "No previous results to compare against." in setup.report.read_text(encoding="utf-8")


def test_the_pause_is_passed_on_to_the_run(setup: EvalSetup) -> None:
    assert main(setup.argv("--pause", "2.5"), env=setup.env, runner=setup.runner()) == 0

    assert setup.calls == [(53, 2.5)]


def test_a_missing_api_key_during_the_run_is_reported_plainly(setup: EvalSetup, capsys: pytest.CaptureFixture[str]) -> None:
    def runner(questions: Sequence[GoldenQuestion], pause: float) -> list[Outcome]:
        raise ProviderNotConfigured("The language model is not configured.")

    assert main(setup.argv(), env=setup.env, runner=runner) == 1

    err = capsys.readouterr().err
    assert "LLM_API_KEY" in err
    assert "Traceback" not in err
    assert not setup.results.exists()


def test_a_bad_golden_set_stops_a_check_before_any_model_call(setup: EvalSetup, capsys: pytest.CaptureFixture[str]) -> None:
    setup.run()
    setup.golden.write_text(json.dumps({"questions": golden_entries()[:10]}), encoding="utf-8")
    setup.calls.clear()

    assert setup.run("--check") == 1

    assert "at least 50 questions" in capsys.readouterr().err
    assert setup.calls == []


# --- eval: --only and --show-chunks --------------------------------------------

SIXTH_MULTI_PART = "A multi-part question number 5?"  # number 26 in the fake golden set
NINTH_MULTI_PART = "A multi-part question number 8?"  # number 29


class RecordingRunner:
    """A runner that remembers which questions it was given."""

    def __init__(self, setup: EvalSetup) -> None:
        self.setup = setup
        self.asked: list[str] = []

    def __call__(self, questions: Sequence[GoldenQuestion], pause: float) -> list[Outcome]:
        self.asked += [item.question for item in questions]
        return self.setup.runner()(questions, pause)


def test_eval_has_an_only_filter_and_a_show_chunks_flag_that_are_off_by_default() -> None:
    parser = build_parser()

    assert parser.parse_args(["eval"]).only is None
    assert parser.parse_args(["eval"]).show_chunks is False
    assert parser.parse_args(["eval", "--only", "26,29"]).only == [26, 29]
    assert parser.parse_args(["eval", "--only", " 3 , 1 "]).only == [3, 1]
    assert parser.parse_args(["eval", "--show-chunks"]).show_chunks is True


@pytest.mark.parametrize("raw", ["", "0", "-3", "a", "1,,2", "1,x", "2.5"])
def test_a_malformed_only_list_is_a_usage_error(raw: str) -> None:
    with pytest.raises(SystemExit) as caught:
        main(["eval", "--only", raw], env={})

    assert caught.value.code == 2


def test_only_cannot_be_combined_with_check() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["eval", "--only", "1", "--check"], env={})

    assert caught.value.code == 2


def test_only_runs_just_the_named_questions_in_golden_order(setup: EvalSetup) -> None:
    runner = RecordingRunner(setup)

    assert main(setup.argv("--only", "29,26,29"), env=setup.env, runner=runner) == 0

    assert runner.asked == [SIXTH_MULTI_PART, NINTH_MULTI_PART]


def test_only_writes_nothing_even_when_results_already_exist(setup: EvalSetup) -> None:
    setup.run()
    results_before = setup.results.read_text(encoding="utf-8")
    setup.report.unlink()

    assert setup.run("--only", "1,2", wrong={FIRST}) == 0

    assert setup.results.read_text(encoding="utf-8") == results_before
    assert not setup.report.exists()


def test_only_does_not_need_or_read_the_results_file(setup: EvalSetup, capsys: pytest.CaptureFixture[str]) -> None:
    setup.results.parent.mkdir(parents=True)
    setup.results.write_text("{ not json", encoding="utf-8")

    assert setup.run("--only", "1") == 0

    assert capsys.readouterr().err == ""
    assert setup.results.read_text(encoding="utf-8") == "{ not json"


def test_only_prints_the_totals_of_the_subset_and_no_comparison(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    setup.run()
    capsys.readouterr()

    assert setup.run("--only", "1,26", wrong={SIXTH_MULTI_PART}) == 0

    out = capsys.readouterr().out
    assert "every check passed: 1/2" in out
    assert "refusal correct: 1/2" in out
    assert "direct: 1/1" in out
    assert "multi-part: 0/1" in out
    assert "compared with" not in out
    assert "results written" not in out


def test_an_only_number_outside_the_golden_set_stops_before_any_model_call(
    setup: EvalSetup,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert setup.run("--only", "26,54") == 1

    err = capsys.readouterr().err
    assert "54" in err
    assert "1 to 53" in err
    assert "Traceback" not in err
    assert setup.calls == []


def test_the_asker_shows_the_retrieval_only_when_asked_to() -> None:
    hit = Hit("fastapi-request-body.md", 2, "# Request body\n\nDeclare a model.", 0.2)

    def retrieve(question: str, user: str, k: int) -> list[Hit]:
        return [hit]

    shown: list[str] = []
    quiet: list[str] = []
    build_ask(retrieve, FakeProvider("A model."), show_chunks=True, emit=shown.append)("What is a body?", "public")
    build_ask(retrieve, FakeProvider("A model."), show_chunks=False, emit=quiet.append)("What is a body?", "public")

    assert any("What is a body?" in line for line in shown)
    assert any("fastapi-request-body.md#2" in line for line in shown)
    assert quiet == []


def test_the_asker_shows_the_retrieval_of_a_refused_question_too() -> None:
    far = Hit("uv-projects.md", 1, "uv init creates a new project.", 0.9)
    shown: list[str] = []
    ask = build_ask(lambda q, u, k: [far], FakeProvider("unused"), show_chunks=True, emit=shown.append)

    response = ask("What is a body?", "public")

    assert response.grounded is False
    assert any("uv-projects.md#1" in line and "not sent" in line for line in shown)
