"""Records shared across the importer: book accounts and imported transactions."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path


@dataclass(frozen=True, slots=True)
class BookAccount:
    """Read-only snapshot of one GnuCash account."""

    guid: str
    full_name: str  # colon-joined path without the root, e.g. "Assets:Bank:Everyday"
    account_type: str  # GnuCash type: BANK, CREDIT, LIABILITY, ...
    code: str | None  # as stored, separators included
    placeholder: bool


@dataclass(frozen=True, slots=True)
class ImportedTransaction:
    """One export row in neutral form, consumed by every later feature (FR-011).

    Never holds a full bank account number: only its last 4 digits.
    """

    account: BookAccount
    last4: str | None  # None when the format has no account column
    date: date
    amount: Decimal  # money out negative, money in positive
    narrative: str  # exactly as in the file
    bank_category: str | None
    bank_id: str | None
    balance_after: Decimal | None  # None when the format has no balance column
    format_name: str
    source_file: Path
    source_line: int
