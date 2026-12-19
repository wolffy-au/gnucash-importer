"""Export formats, loaded from a TOML formats file (contracts/formats-file.md).

Formats are data, not code: supporting another bank means adding a definition to the
formats file (FR-017, FR-022).
"""

import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any, NoReturn

from gnucash_importer.errors import DataError, FormatsFileError, Problem

DEFAULT_FORMATS_RESOURCE = "formats.toml"
DEFAULT_SOURCE = f"{DEFAULT_FORMATS_RESOURCE} (shipped default)"


class RowOrder(StrEnum):
    """The order of an export's rows within each account."""

    NEWEST_FIRST = "newest-first"
    OLDEST_FIRST = "oldest-first"


class MoneyOut(StrEnum):
    """Which sign a signed amount column uses for money out."""

    NEGATIVE = "negative"
    POSITIVE = "positive"


@dataclass(frozen=True, slots=True)
class DebitCreditAmount:
    """Separate columns for money out (debit) and money in (credit); exactly one per row."""

    debit_column: str
    credit_column: str

    @property
    def columns(self) -> tuple[str, ...]:
        """The amount columns, debit first."""
        return (self.debit_column, self.credit_column)


@dataclass(frozen=True, slots=True)
class SignedAmount:
    """One signed amount column; `money_out` says which sign means money out."""

    column: str
    money_out: MoneyOut

    @property
    def columns(self) -> tuple[str, ...]:
        """The one amount column."""
        return (self.column,)


@dataclass(frozen=True, slots=True)
class ExportFormat:
    """One export layout from the formats file (FR-017)."""

    name: str
    date_column: str
    narrative_column: str
    date_format: str
    amount: DebitCreditAmount | SignedAmount
    row_order: RowOrder
    account_column: str | None = None
    balance_column: str | None = None
    category_column: str | None = None
    bank_id_column: str | None = None

    @property
    def required_columns(self) -> tuple[str, ...]:
        """Every column the format names; a matching header contains all of them."""
        optional = (
            self.account_column,
            self.balance_column,
            self.category_column,
            self.bank_id_column,
        )
        named = (self.date_column, self.narrative_column, *self.amount.columns, *optional)
        return tuple(column for column in named if column is not None)

    def missing_columns(self, header: Iterable[str]) -> tuple[str, ...]:
        """Return the required columns the header lacks, in definition order."""
        present = {cell.strip() for cell in header}
        return tuple(column for column in self.required_columns if column not in present)

    def matches(self, header: Iterable[str]) -> bool:
        """True when the header contains every required column (FR-018)."""
        return not self.missing_columns(header)


@dataclass(frozen=True, slots=True)
class FormatRegistry:
    """The formats loaded from one formats file."""

    source: str  # the file, as named in messages
    formats: tuple[ExportFormat, ...]

    @classmethod
    def load(cls, path: Path | None) -> "FormatRegistry":
        """Load and validate the formats file at `path`, or the shipped default when None.

        Raises FormatsFileError listing every problem in the file (FR-022). A path that
        cannot be opened is the caller's usage error (OSError propagates).
        """
        if path is None:
            resource = resources.files("gnucash_importer").joinpath(DEFAULT_FORMATS_RESOURCE)
            data, source = resource.read_bytes(), DEFAULT_SOURCE
        else:
            # `path` is a formats file the local, single-user CLI's caller named on the
            # command line (see AGENTS.md): resolving it only normalises `.`/`..`/symlinks,
            # it does not grant access beyond what the invoking user already has.
            path = path.resolve()
            data, source = path.read_bytes(), str(path)
        return cls(source=source, formats=_FormatsFile(Path(source)).parse(data))

    @property
    def names(self) -> tuple[str, ...]:
        """The format names, in file order."""
        return tuple(fmt.name for fmt in self.formats)

    def get(self, name: str) -> ExportFormat | None:
        """Return the format with this name, if any."""
        return next((fmt for fmt in self.formats if fmt.name == name), None)

    def recognise(self, header: Iterable[str], file: Path) -> ExportFormat:
        """Return the one format whose required columns the header holds (FR-018).

        Raises DataError naming `file` when no format or several formats match.
        """
        cells = tuple(header)
        matching = [fmt for fmt in self.formats if fmt.matches(cells)]
        if len(matching) == 1:
            return matching[0]
        if matching:
            names = ", ".join(fmt.name for fmt in matching)
            message = f"header matches more than one format: {names}; name one with --format"
        else:
            supported = ", ".join(self.names)
            message = f"header matches no supported format; supported formats: {supported}"
        raise DataError([Problem(message, file=file)])


_NAME = re.compile(r"[a-z0-9-]+")
_ALLOWED_DATE_DIRECTIVES = "dmYybB"
_DAY, _MONTH, _YEAR = frozenset("d"), frozenset("mbB"), frozenset("Yy")
_TIME_DIRECTIVES = frozenset("HIMSpfzZ")
_TEXT_SETTINGS = ("name", "date_column", "narrative_column", "date_format", "row_order")
_COLUMN_SETTINGS = ("date_column", "narrative_column")
_OPTIONAL_COLUMNS = ("account_column", "balance_column", "category_column", "bank_id_column")
_AMOUNT = "amount"
_FORMAT_SETTINGS = (*_TEXT_SETTINGS, *_OPTIONAL_COLUMNS, _AMOUNT)
_DEBIT_CREDIT, _SIGNED = "debit-credit", "signed"
_AMOUNT_SETTINGS = {
    _DEBIT_CREDIT: ("debit_column", "credit_column"),
    _SIGNED: ("column", "money_out"),
}
_FORMATS_KEY = "format"


def _expected(values: Iterable[str]) -> str:
    return " or ".join(f'"{value}"' for value in values)


class _FormatsFile:
    """Parses one formats file, collecting a problem for each invalid setting."""

    def __init__(self, file: Path) -> None:
        self.file = file
        self.problems: list[Problem] = []

    def parse(self, data: bytes) -> tuple[ExportFormat, ...]:
        """Return the file's formats, or raise FormatsFileError listing every problem."""
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self._fail(None, "not valid UTF-8 text; save the formats file as UTF-8")
        try:
            document = tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            self._fail(None, f"invalid TOML: {error}")
        tables = self._tables(document)
        formats = [self._format(index, table) for index, table in enumerate(tables, 1)]
        seen: set[str] = set()
        for fmt in formats:
            if fmt is not None and fmt.name in seen:
                self._problem(None, f'duplicate format name "{fmt.name}"')
            if fmt is not None:
                seen.add(fmt.name)
        if self.problems:
            raise FormatsFileError(self.problems)
        return tuple(fmt for fmt in formats if fmt is not None)

    def _problem(self, field: str | None, message: str) -> None:
        self.problems.append(Problem(message, file=self.file, field=field))

    def _fail(self, field: str | None, message: str) -> NoReturn:
        self._problem(field, message)
        raise FormatsFileError(self.problems)

    def _tables(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        for key in document:
            if key != _FORMATS_KEY:
                self._problem(key, "unknown setting")
        tables = document.get(_FORMATS_KEY, [])
        if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
            self._fail(_FORMATS_KEY, "must be a list of [[format]] tables")
        if not tables:
            self._fail(None, "no formats defined")
        return tables

    def _format(self, index: int, table: Mapping[str, Any]) -> ExportFormat | None:
        name = table.get("name")
        label = f'format "{name}"' if isinstance(name, str) and name.strip() else f"format {index}"
        prefix = f"{label}: "
        before = len(self.problems)
        self._unknown(prefix, table, _FORMAT_SETTINGS)
        text = {key: self._text(prefix, table, key, required=True) for key in _TEXT_SETTINGS}
        optional = {
            key: self._text(prefix, table, key, required=False) for key in _OPTIONAL_COLUMNS
        }
        if text["name"] is not None and not _NAME.fullmatch(text["name"]):
            self._problem(f"{prefix}name", "must be lowercase letters, digits and hyphens")
        if text["date_format"] is not None:
            self._date_format(f"{prefix}date_format", text["date_format"])
        row_order = self._choice(f"{prefix}row_order", text["row_order"], RowOrder)
        amount = self._amount(f"{prefix}{_AMOUNT}", table.get(_AMOUNT))
        roles = [(key, text[key]) for key in _COLUMN_SETTINGS]
        roles += [(key, optional[key]) for key in _OPTIONAL_COLUMNS]
        if amount is not None:
            roles += [(f"{_AMOUNT}.{key}", column) for key, column in _amount_columns(amount)]
        self._one_role_each(prefix, roles)
        if len(self.problems) > before:
            return None
        return ExportFormat(
            name=_known(text["name"]),
            date_column=_known(text["date_column"]),
            narrative_column=_known(text["narrative_column"]),
            date_format=_known(text["date_format"]),
            amount=_known(amount),
            row_order=_known(row_order),
            account_column=optional["account_column"],
            balance_column=optional["balance_column"],
            category_column=optional["category_column"],
            bank_id_column=optional["bank_id_column"],
        )

    def _unknown(self, prefix: str, table: Mapping[str, Any], known: Iterable[str]) -> None:
        for key in table:
            if key not in known:
                self._problem(f"{prefix}{key}", "unknown setting")

    def _text(
        self, prefix: str, table: Mapping[str, Any], key: str, *, required: bool
    ) -> str | None:
        field = f"{prefix}{key}"
        if key not in table:
            if required:
                self._problem(field, "is required")
            return None
        value = table[key]
        if not isinstance(value, str):
            self._problem(field, "must be text")
            return None
        if not value.strip():
            self._problem(field, "must not be empty")
            return None
        return value if key == "date_format" else value.strip()

    def _choice[E: StrEnum](self, field: str, value: str | None, choices: type[E]) -> E | None:
        if value is None:
            return None
        try:
            return choices(value)
        except ValueError:
            expected = _expected(choice.value for choice in choices)
            self._problem(field, f'unknown value "{value}"; expected {expected}')
            return None

    def _date_format(self, field: str, pattern: str) -> None:
        directives = re.findall(r"%(.?)", pattern.replace("%%", ""))
        for directive in directives:
            if directive in _TIME_DIRECTIVES:
                self._problem(
                    field,
                    f'"{pattern}" uses a time directive (%{directive}); only date directives '
                    "are allowed",
                )
                return
            if not directive or directive not in _ALLOWED_DATE_DIRECTIVES:
                allowed = " ".join(f"%{d}" for d in _ALLOWED_DATE_DIRECTIVES)
                self._problem(
                    field,
                    f'"{pattern}" uses an unsupported directive (%{directive}); allowed: {allowed}',
                )
                return
        used = set(directives)
        if not (used & _DAY and used & _MONTH and used & _YEAR):
            self._problem(field, f'"{pattern}" must contain a day, a month and a year')

    def _amount(self, field: str, table: object) -> DebitCreditAmount | SignedAmount | None:
        if table is None:
            self._problem(field, "is required")
            return None
        if not isinstance(table, dict):
            self._problem(field, "must be a table")
            return None
        prefix = f"{field}."
        style = self._text(prefix, table, "style", required=True)
        if style is None:
            return None
        if style not in _AMOUNT_SETTINGS:
            expected = _expected(_AMOUNT_SETTINGS)
            self._problem(f"{prefix}style", f'unknown value "{style}"; expected {expected}')
            return None
        settings = _AMOUNT_SETTINGS[style]
        self._unknown(prefix, table, ("style", *settings))
        values = {key: self._text(prefix, table, key, required=True) for key in settings}
        if style == _DEBIT_CREDIT:
            debit, credit = values["debit_column"], values["credit_column"]
            if debit is None or credit is None:
                return None
            return DebitCreditAmount(debit_column=debit, credit_column=credit)
        money_out = self._choice(f"{prefix}money_out", values["money_out"], MoneyOut)
        column = values["column"]
        if column is None or money_out is None:
            return None
        return SignedAmount(column=column, money_out=money_out)

    def _one_role_each(self, prefix: str, roles: list[tuple[str, str | None]]) -> None:
        first_role: dict[str, str] = {}
        for role, column in roles:
            if column is None:
                continue
            if column in first_role:
                self._problem(
                    f"{prefix}{role}",
                    f'"{column}" is already the {first_role[column]}; one column may play only '
                    "one role",
                )
            else:
                first_role[column] = role


def _amount_columns(amount: DebitCreditAmount | SignedAmount) -> list[tuple[str, str]]:
    if isinstance(amount, SignedAmount):
        return [("column", amount.column)]
    return [("debit_column", amount.debit_column), ("credit_column", amount.credit_column)]


def _known[T](value: T | None) -> T:
    if value is None:  # pragma: no cover - callers return early when a problem was recorded
        raise ValueError("validated value missing")
    return value
