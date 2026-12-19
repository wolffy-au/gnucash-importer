"""Read one bank CSV export, by its format, into rows and problems.

Values are never evaluated or passed anywhere else: they are parsed as dates and exact
decimals, or kept as text. Problems are collected, not raised, so every one is reported at
once (FR-009).
"""

import _csv
import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from gnucash_importer.errors import DataError, Problem
from gnucash_importer.parsers.formats import ExportFormat, MoneyOut, SignedAmount

ENCODING = "utf-8-sig"  # strips a byte-order mark
THOUSANDS_SEPARATOR = ","
# Digits (optionally grouped in thousands), optional decimals, after an optional leading
# minus handled separately in _is_number: one combined regex was too complex (python:S5843).
# ASCII digits only: Decimal would also accept other scripts' digits, "NaN" and exponents.
_GROUPED = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", re.ASCII)
_PLAIN = re.compile(r"\d+(?:\.\d+)?", re.ASCII)
_LEADING_DOT = re.compile(r"\.\d+", re.ASCII)


def _is_number(text: str) -> bool:
    """Whether `text` is a signed, optionally thousands-grouped decimal amount."""
    body = text.removeprefix("-")
    return bool(_GROUPED.fullmatch(body) or _PLAIN.fullmatch(body) or _LEADING_DOT.fullmatch(body))


@dataclass(frozen=True, slots=True)
class ExportRow:
    """One parsed export row, not yet mapped to a GnuCash account."""

    file: Path
    line: int
    account_value: str | None
    date: date
    amount: Decimal  # money out negative
    narrative: str  # exactly as in the file
    balance: Decimal | None
    category: str | None
    bank_id: str | None


@dataclass(frozen=True, slots=True)
class ParsedExport:
    """The rows of one export file and the problems found reading it."""

    file: Path
    rows: tuple[ExportRow, ...]
    problems: tuple[Problem, ...]


def read_header(path: Path) -> tuple[str, ...]:
    """Return the file's header cells, trimmed; empty when the file is empty.

    Raises DataError naming the file when it is not UTF-8 text.
    """
    text = _read_text(path)
    if isinstance(text, Problem):
        raise DataError([text])
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        return _header(reader)
    except csv.Error as error:
        raise DataError([_csv_problem(path, reader, error)]) from error


def read_export(path: Path, fmt: ExportFormat) -> ParsedExport:
    """Read every row of the export at `path` in format `fmt`, collecting every problem."""
    text = _read_text(path)
    if isinstance(text, Problem):
        return _failed(path, text)
    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = _header(reader)
    except csv.Error as error:
        return _failed(path, _csv_problem(path, reader, error))
    if not header:
        return _failed(path, Problem("the file is empty; format not recognised", file=path))
    missing = fmt.missing_columns(header)
    if missing:
        message = f"missing columns for format {fmt.name}: {', '.join(missing)}"
        return _failed(path, Problem(message, file=path))
    columns = {name: index for index, name in enumerate(header)}
    rows: list[ExportRow] = []
    problems: list[Problem] = []
    try:
        for line, cells in _records(reader):
            values = {name: cells[i] if i < len(cells) else "" for name, i in columns.items()}
            row = _RowReader(path, line, values, fmt)
            parsed = row.parse()
            if parsed is None:
                problems.extend(row.problems)
            else:
                rows.append(parsed)
    except csv.Error as error:  # e.g. a field over the csv module's size limit
        problems.append(_csv_problem(path, reader, error))
    return ParsedExport(file=path, rows=tuple(rows), problems=tuple(problems))


def _read_text(path: Path) -> str | Problem:
    # `path` is a bank export the local, single-user CLI's caller named on the command
    # line (see AGENTS.md): resolving it only normalises `.`/`..`/symlinks, it does not
    # grant access beyond what the invoking user already has.
    data = path.resolve().read_bytes()
    try:
        return data.decode(ENCODING)
    except UnicodeDecodeError as error:
        return Problem(
            f"not valid UTF-8 text (byte {data[error.start]:#04x} at offset {error.start}); "
            "save the export as UTF-8",
            file=path,
        )


def _csv_problem(path: Path, reader: "_csv.Reader", error: csv.Error) -> Problem:
    return Problem(f"not readable as CSV: {error}", file=path, line=reader.line_num)


def _failed(path: Path, problem: Problem) -> ParsedExport:
    return ParsedExport(file=path, rows=(), problems=(problem,))


def _header(reader: Iterator[list[str]]) -> tuple[str, ...]:
    return tuple(cell.strip() for cell in next(reader, []))


def _records(reader: "_csv.Reader") -> Iterator[tuple[int, list[str]]]:
    """Yield (starting line, cells) for each record that is not blank."""
    previous_end = reader.line_num
    for cells in reader:
        start = previous_end + 1
        previous_end = reader.line_num
        if any(cell.strip() for cell in cells):
            yield start, cells


class _RowReader:
    """Parses one row's fields, recording a problem for each field that is wrong."""

    def __init__(self, path: Path, line: int, values: dict[str, str], fmt: ExportFormat):
        self.path = path
        self.line = line
        self.values = values
        self.fmt = fmt
        self.problems: list[Problem] = []

    def parse(self) -> ExportRow | None:
        """Return the parsed row, or None when any field had a problem."""
        fmt = self.fmt
        row_date = self._date()
        amount = self._amount()
        balance = self._number(fmt.balance_column) if fmt.balance_column else None
        if fmt.account_column is not None and not self.values[fmt.account_column].strip():
            self._problem(fmt.account_column, "is empty")
        if row_date is None or amount is None or self.problems:
            return None
        return ExportRow(
            file=self.path,
            line=self.line,
            account_value=self._optional(fmt.account_column),
            date=row_date,
            amount=amount,
            narrative=self.values[fmt.narrative_column],
            balance=balance,
            category=self._optional(fmt.category_column),
            bank_id=self._optional(fmt.bank_id_column),
        )

    def _problem(self, field: str, message: str) -> None:
        self.problems.append(Problem(message, file=self.path, line=self.line, field=field))

    def _optional(self, column: str | None) -> str | None:
        return (self.values[column].strip() or None) if column is not None else None

    def _date(self) -> date | None:
        column = self.fmt.date_column
        text = self.values[column].strip()
        try:
            return datetime.strptime(text, self.fmt.date_format).date()
        except ValueError:
            self._problem(
                column,
                f'"{text}" is not a valid date for format {self.fmt.name} ({self.fmt.date_format})',
            )
            return None

    def _amount(self) -> Decimal | None:
        """Return the amount with money out negative, whatever the format's convention."""
        rule = self.fmt.amount
        if isinstance(rule, SignedAmount):
            value = self._number(rule.column)
            if value is None or rule.money_out is MoneyOut.NEGATIVE:
                return value
            return -value
        debit = self.values[rule.debit_column].strip()
        credit = self.values[rule.credit_column].strip()
        if bool(debit) == bool(credit):
            state = "both are set" if debit else "neither is set"
            self._problem(
                f"{rule.debit_column}/{rule.credit_column}", f"{state}; exactly one must be"
            )
            return None
        column = rule.debit_column if debit else rule.credit_column
        value = self._number(column)
        if value is not None and value < 0:
            self._problem(
                column,
                f'"{self.values[column].strip()}" is negative; debit and credit amounts are '
                "written without a minus sign",
            )
            return None
        return -value if debit and value is not None else value

    def _number(self, column: str) -> Decimal | None:
        text = self.values[column].strip()
        if not text:
            self._problem(column, "is empty")
            return None
        if not _is_number(text):
            self._problem(column, f'"{text}" is not a number')
            return None
        return Decimal(text.replace(THOUSANDS_SEPARATOR, ""))
