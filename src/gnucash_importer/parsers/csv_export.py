"""Read one bank CSV export, by its format, into rows and problems.

Values are never evaluated or passed anywhere else: they are parsed as dates and exact
decimals, or kept as text. Problems are collected, not raised, so every one is reported at
once (FR-009).
"""

import _csv
import csv
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from gnucash_importer.errors import Problem
from gnucash_importer.parsers.formats import DebitCreditAmount, ExportFormat

ENCODING = "utf-8-sig"  # strips a byte-order mark
THOUSANDS_SEPARATOR = ","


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


class _RowError(Exception):
    def __init__(self, field: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.message = message


def read_header(path: Path) -> tuple[str, ...]:
    """Return the file's header cells, trimmed; empty when the file has no header."""
    with path.open(encoding=ENCODING, newline="") as handle:
        first = next(csv.reader(handle), [])
    return tuple(cell.strip() for cell in first)


def read_export(path: Path, fmt: ExportFormat) -> ParsedExport:
    """Read every row of the export at `path` in format `fmt`."""
    rows: list[ExportRow] = []
    problems: list[Problem] = []
    with path.open(encoding=ENCODING, newline="") as handle:
        reader = csv.reader(handle)
        header = tuple(cell.strip() for cell in next(reader, []))
        columns = {name: index for index, name in enumerate(header)}
        for line, cells in _records(reader):
            values = {name: cells[i] if i < len(cells) else "" for name, i in columns.items()}
            try:
                rows.append(_row(path, line, values, fmt))
            except _RowError as error:
                problems.append(Problem(error.message, file=path, line=line, field=error.field))
    return ParsedExport(file=path, rows=tuple(rows), problems=tuple(problems))


def _records(reader: "_csv.Reader") -> Iterator[tuple[int, list[str]]]:
    """Yield (starting line, cells) for each non-blank record."""
    previous_end = reader.line_num
    for cells in reader:
        start = previous_end + 1
        previous_end = reader.line_num
        if any(cell.strip() for cell in cells):
            yield start, cells


def _row(path: Path, line: int, values: dict[str, str], fmt: ExportFormat) -> ExportRow:
    balance_text = _optional(values, fmt.balance_column)
    return ExportRow(
        file=path,
        line=line,
        account_value=_optional(values, fmt.account_column),
        date=_date(values[fmt.date_column], fmt),
        amount=_amount(values, fmt),
        narrative=values[fmt.narrative_column],
        balance=(
            _decimal(balance_text, fmt.balance_column)
            if balance_text is not None and fmt.balance_column is not None
            else None
        ),
        category=_optional(values, fmt.category_column),
        bank_id=_optional(values, fmt.bank_id_column),
    )


def _optional(values: dict[str, str], column: str | None) -> str | None:
    if column is None:
        return None
    return values[column].strip() or None


def _date(text: str, fmt: ExportFormat) -> date:
    return datetime.strptime(text.strip(), fmt.date_format).date()


def _amount(values: dict[str, str], fmt: ExportFormat) -> Decimal:
    rule = fmt.amount
    if not isinstance(rule, DebitCreditAmount):
        raise NotImplementedError("signed amounts")  # US4
    debit = values[rule.debit_column].strip()
    if debit:
        return -_decimal(debit, rule.debit_column)
    return _decimal(values[rule.credit_column].strip(), rule.credit_column)


def _decimal(text: str, field: str) -> Decimal:
    return Decimal(text.strip().replace(THOUSANDS_SEPARATOR, ""))
