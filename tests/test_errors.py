from pathlib import Path

import pytest

from gnucash_importer.errors import (
    EXIT_DATA,
    EXIT_USAGE,
    BookError,
    DataError,
    FormatsFileError,
    ImporterError,
    Problem,
    RulesFileError,
    UsageError,
)


def test_problem_renders_file_line_field_and_message() -> None:
    problem = Problem("is not a valid date", file=Path("nov.csv"), line=14, field="Date")
    assert problem.render() == "nov.csv:14: Date: is not a valid date"


def test_problem_renders_a_line_range() -> None:
    problem = Problem(
        "balance does not follow",
        file=Path("nov.csv"),
        line=40,
        end_line=41,
        field="account …3333",
    )
    assert problem.render() == "nov.csv:40-41: account …3333: balance does not follow"


def test_problem_omits_the_parts_it_does_not_have() -> None:
    assert Problem("bad", file=Path("a.csv")).render() == "a.csv: bad"
    assert Problem("bad", field="Date").render() == "Date: bad"
    assert Problem("bad").render() == "bad"
    assert Problem("bad", file=Path("a.csv"), field="Date").render() == "a.csv: Date: bad"


def test_problem_with_a_line_but_no_file_still_shows_the_line() -> None:
    assert Problem("bad", line=3).render() == "3: bad"


def test_problem_with_end_line_equal_to_line_shows_one_line() -> None:
    assert Problem("bad", file=Path("a.csv"), line=5, end_line=5).render() == "a.csv:5: bad"


def test_usage_error_exits_2_with_its_message() -> None:
    error = UsageError("export not found: a.csv")
    assert isinstance(error, ImporterError)
    assert error.exit_code == EXIT_USAGE == 2
    assert str(error) == "export not found: a.csv"


def test_data_error_carries_every_problem_and_exits_3() -> None:
    problems = [Problem("one", line=1), Problem("two", line=2)]
    error = DataError(problems)
    assert error.exit_code == EXIT_DATA == 3
    assert error.problems == tuple(problems)
    assert str(error) == "1: one\n2: two"


def test_data_error_needs_at_least_one_problem() -> None:
    with pytest.raises(ValueError, match="at least one problem"):
        DataError([])


@pytest.mark.parametrize("error_type", [FormatsFileError, BookError, RulesFileError])
def test_formats_and_book_errors_are_data_errors(error_type: type[DataError]) -> None:
    error = error_type([Problem("bad", file=Path("x"))])
    assert isinstance(error, DataError)
    assert error.exit_code == EXIT_DATA
