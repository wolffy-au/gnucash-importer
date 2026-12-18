"""Resolve an export's account value to one GnuCash account (FR-006, FR-007, FR-023).

`last4` is the only function that sees a full account value and returns part of it: every
output carries the last 4 digits only (FR-013).
"""

from dataclasses import dataclass
from enum import StrEnum

from gnucash_importer.book import BookAccounts
from gnucash_importer.models import BookAccount

SHOWN_DIGITS = 4


class MappingOutcome(StrEnum):
    """How resolving one account value ended."""

    RESOLVED = "resolved"
    SKIPPED = "skipped"  # in neither the CSV account map nor any code (FR-023)
    AMBIGUOUS = "ambiguous"  # more than one code matches (FR-007)
    PLACEHOLDER = "placeholder"  # the matched account takes no transactions (FR-007)
    STALE_MAP = "stale-map"  # CSV account map entry whose account is gone (FR-007)


class MappingSource(StrEnum):
    """What the account was found by."""

    CSV_MAP = "csv-map"
    CODE = "code"
    NAMED = "named"


@dataclass(frozen=True, slots=True)
class AccountMapping:
    """The result of resolving one account value. Never holds the full value."""

    last4: str | None
    outcome: MappingOutcome
    account: BookAccount | None = None
    source: MappingSource | None = None
    candidates: tuple[BookAccount, ...] = ()


def digits(value: str) -> str:
    """Return only the digits of `value`."""
    return "".join(char for char in value if char.isdigit())


def last4(value: str) -> str:
    """Return the last 4 digits of an account value (its last 4 characters if it has none)."""
    return (digits(value) or value)[-SHOWN_DIGITS:]


def resolve_account(value: str, accounts: BookAccounts) -> AccountMapping:
    """Resolve an export account value: CSV account map first, then account codes."""
    shown = last4(value)
    guid = accounts.csv_account_map.get(value)
    if guid is not None:
        return _resolved(shown, accounts.by_guid[guid], MappingSource.CSV_MAP)
    wanted = digits(value)
    coded = [(digits(account.code or ""), account) for account in accounts.codes()]
    exact = [account for code, account in coded if code == wanted]
    if not exact:
        exact = [account for code, account in coded if code and wanted.endswith(code)]
    return _resolved(shown, exact[0], MappingSource.CODE)


def _resolved(shown: str, account: BookAccount, source: MappingSource) -> AccountMapping:
    return AccountMapping(
        last4=shown, outcome=MappingOutcome.RESOLVED, account=account, source=source
    )
