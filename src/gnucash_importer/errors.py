"""Problems found in the input, and the errors that stop a run with an exit code."""

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

EXIT_OK = 0
EXIT_UNEXPECTED = 1
EXIT_USAGE = 2
EXIT_DATA = 3
EXIT_RECONCILIATION = 4


@dataclass(frozen=True, slots=True)
class Problem:
    """One thing wrong with the input, located as precisely as it can be.

    Rendered as `file:line[-end_line]: field: message`; parts that are not known are left out.
    `field` names a column, a setting or an account (`account …1234`), never a full number.
    """

    message: str
    file: Path | None = None
    line: int | None = None
    end_line: int | None = None
    field: str | None = None

    def render(self) -> str:
        """Return the problem as one line of user output."""
        location = str(self.file) if self.file is not None else ""
        if self.line is not None:
            lines = str(self.line)
            if self.end_line is not None and self.end_line != self.line:
                lines = f"{lines}-{self.end_line}"
            location = f"{location}:{lines}" if location else lines
        parts = [part for part in (location, self.field) if part]
        return ": ".join([*parts, self.message])


class ImporterError(Exception):
    """Base of every error the importer reports to the user."""

    exit_code = EXIT_UNEXPECTED


class UsageError(ImporterError):
    """Bad options, or a path that does not exist or cannot be opened (FR-015)."""

    exit_code = EXIT_USAGE


class DataError(ImporterError):
    """The content of a file is wrong; carries every problem found, so all are shown at once."""

    exit_code = EXIT_DATA

    def __init__(self, problems: Iterable[Problem]) -> None:
        self.problems = tuple(problems)
        if not self.problems:
            raise ValueError("a DataError needs at least one problem")
        super().__init__("\n".join(problem.render() for problem in self.problems))


class FormatsFileError(DataError):
    """The formats file cannot be used; nothing else is read (FR-022)."""


class RulesFileError(DataError):
    """The rules file fails to parse, or a rule names a missing/placeholder account (FR-015)."""


class BookError(DataError):
    """The GnuCash book cannot be read."""
