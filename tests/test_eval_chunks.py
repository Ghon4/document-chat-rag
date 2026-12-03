"""How a run shows what it retrieved. Fake chunks only, no network."""

from python_ai.ask import MAX_DISTANCE, Retrieval, Search
from python_ai.evals import chunk_heading, retrieval_lines
from python_ai.search import Hit

QUESTION = "In FastAPI, how do I declare a body model and add my own rule to one of its fields?"
PART_1 = "In FastAPI, how do I declare a body model"
PART_2 = "add my own rule to one of its fields"

BODY = Hit("fastapi-request-body.md", 2, "# Request body\n\nDeclare the body as a model.", 0.2)
RULE = Hit("pydantic-validators.md", 5, "Some text first\n\n## Field validators\n\nAdd a rule.", 0.41)
FAR = Hit("uv-projects.md", 1, "uv init creates a new project.", MAX_DISTANCE + 0.1)


def split_retrieval() -> Retrieval:
    return Retrieval(
        parts=[PART_1, PART_2],
        searches=[
            Search("whole question", QUESTION, [BODY, FAR]),
            Search("part 1", PART_1, [BODY]),
            Search("part 2", PART_2, [RULE]),
        ],
        hits=[BODY, RULE, FAR],
    )


def chunk_line(lines: list[str], source: str) -> str:
    matching = [line for line in lines if source in line]
    assert len(matching) == 1, lines
    return matching[0]


def test_the_question_and_the_parts_it_was_split_into_are_printed() -> None:
    lines = retrieval_lines(QUESTION, split_retrieval())

    assert QUESTION in lines[0]
    assert "split into 2 parts" in "\n".join(lines)
    assert any(line.strip() == f"part 1: {PART_1}" for line in lines)
    assert any(line.strip() == f"part 2: {PART_2}" for line in lines)


def test_a_question_that_was_not_split_says_so() -> None:
    whole = Retrieval(parts=[QUESTION], searches=[Search("whole question", QUESTION, [BODY])], hits=[BODY])

    text = "\n".join(retrieval_lines(QUESTION, whole))

    assert "not split" in text
    assert "part 1" not in text


def test_every_chunk_shows_its_source_heading_distance_and_the_searches_that_found_it() -> None:
    lines = retrieval_lines(QUESTION, split_retrieval())

    body = chunk_line(lines, "fastapi-request-body.md")
    assert "0.2000" in body
    assert "fastapi-request-body.md#2" in body
    assert "# Request body" in body
    assert "whole question, part 1" in body

    rule = chunk_line(lines, "pydantic-validators.md")
    assert "0.4100" in rule
    assert "## Field validators" in rule
    assert "part 2" in rule
    assert "whole question" not in rule


def test_a_chunk_further_than_the_limit_is_marked_as_not_sent() -> None:
    lines = retrieval_lines(QUESTION, split_retrieval())

    assert "not sent" in chunk_line(lines, "uv-projects.md")
    assert "not sent" not in chunk_line(lines, "fastapi-request-body.md")


def test_the_number_of_chunks_and_how_many_were_sent_are_counted() -> None:
    text = "\n".join(retrieval_lines(QUESTION, split_retrieval()))

    assert "3 chunks retrieved, 2 sent to the model" in text


def test_no_chunks_at_all_is_said_plainly() -> None:
    empty = Retrieval(parts=[QUESTION], searches=[Search("whole question", QUESTION, [])], hits=[])

    text = "\n".join(retrieval_lines(QUESTION, empty))

    assert "no chunks retrieved" in text


def test_the_heading_is_the_first_markdown_heading_else_the_first_line() -> None:
    assert chunk_heading("# Title\n\nbody") == "# Title"
    assert chunk_heading("tail of an earlier paragraph\n\n## Later heading\n\nbody") == "## Later heading"
    assert chunk_heading("\n\nfirst line of prose\nsecond line") == "first line of prose"
    assert chunk_heading("") == ""


def test_a_code_comment_that_starts_with_a_hash_is_not_a_heading() -> None:
    assert chunk_heading("#> hello\n\n## Faux immutability\n\nbody") == "## Faux immutability"
    assert chunk_heading("#!/usr/bin/env python\nprint(1)") == "#!/usr/bin/env python"


def test_a_long_heading_is_cut_to_one_short_line() -> None:
    heading = chunk_heading("word " * 60)

    assert len(heading) <= 80
    assert heading.endswith("...")
    assert "\n" not in heading
