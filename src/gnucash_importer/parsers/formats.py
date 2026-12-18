"""Export formats, loaded from a TOML formats file (contracts/formats-file.md).

Formats are data, not code: supporting another bank means adding a definition to the
formats file (FR-017, FR-022).
"""

import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from pathlib import Path
from typing import Any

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
        return (self.debit_column, self.credit_column)


@dataclass(frozen=True, slots=True)
class SignedAmount:
    """One signed amount column; `money_out` says which sign means money out."""

    column: str
    money_out: MoneyOut

    @property
    def columns(self) -> tuple[str, ...]:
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
        """Load the formats file at `path`, or the shipped default when `path` is None."""
        if path is None:
            text = resources.files("gnucash_importer").joinpath(DEFAULT_FORMATS_RESOURCE)
            data = tomllib.loads(text.read_text(encoding="utf-8"))
            source = DEFAULT_SOURCE
        else:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            source = str(path)
        return cls(source=source, formats=tuple(_format(table) for table in data["format"]))


def _format(table: Mapping[str, Any]) -> ExportFormat:
    return ExportFormat(
        name=table["name"],
        date_column=table["date_column"],
        narrative_column=table["narrative_column"],
        date_format=table["date_format"],
        amount=_amount(table["amount"]),
        row_order=RowOrder(table["row_order"]),
        account_column=table.get("account_column"),
        balance_column=table.get("balance_column"),
        category_column=table.get("category_column"),
        bank_id_column=table.get("bank_id_column"),
    )


def _amount(table: Mapping[str, Any]) -> DebitCreditAmount | SignedAmount:
    if table["style"] == "signed":
        return SignedAmount(column=table["column"], money_out=MoneyOut(table["money_out"]))
    return DebitCreditAmount(
        debit_column=table["debit_column"], credit_column=table["credit_column"]
    )
