"""Resolve an export's account value to one GnuCash account (FR-006, FR-007, FR-023).

`last4` is the only function that sees a full account value and returns part of it: every
output carries the last 4 digits only (FR-013).
"""

from dataclasses import dataclass
from enum import StrEnum

from gnucash_importer.book import BookAccounts
from gnucash_importer.errors import DataError, Problem
from gnucash_importer.models import BookAccount

SHOWN_DIGITS = 4
ASCII_DIGITS = frozenset("0123456789")
ACCOUNT_OPTION = "--account"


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
    """Return only the ASCII digits of `value`."""
    return "".join(char for char in value if char in ASCII_DIGITS)


def last4(value: str) -> str:
    """Return the last 4 digits of an account value (its last 4 characters if it has none)."""
    return (digits(value) or value)[-SHOWN_DIGITS:]


def resolve_account(value: str, accounts: BookAccounts) -> AccountMapping:
    """Resolve an export account value: CSV account map first, then account codes.

    Never guesses: several matching codes are AMBIGUOUS, and a CSV map entry whose account
    is gone is STALE_MAP without trying the codes (FR-007).

    Deliberately does not also try `BookAccount.online_id` as a mapping source: GnuCash's own
    importers build it differently per import method (OFX uses libofx's ACCTID, AqBanking
    builds bankcode+accountnumber) and a bank CSV export's account column is neither, so
    equality would either never match or, worse, coincidentally match the wrong account by
    overlapping digits (research.md, "account-level online_id as a mapping source").
    """
    shown = last4(value)
    guid = accounts.csv_account_map.get(value)
    if guid is not None:
        account = accounts.by_guid.get(guid)
        if account is None:
            return AccountMapping(shown, MappingOutcome.STALE_MAP, source=MappingSource.CSV_MAP)
        return _found(shown, account, MappingSource.CSV_MAP)
    wanted = digits(value)
    if not wanted:  # only the CSV account map can hold a value without digits
        return AccountMapping(shown, MappingOutcome.SKIPPED)
    coded = [(digits(account.code or ""), account) for account in accounts.codes()]
    matches = [account for code, account in coded if code == wanted]
    if not matches:
        matches = [account for code, account in coded if code and wanted.endswith(code)]
    if not matches:
        return AccountMapping(shown, MappingOutcome.SKIPPED)
    if len(matches) > 1:
        return AccountMapping(shown, MappingOutcome.AMBIGUOUS, candidates=tuple(matches))
    return _found(shown, matches[0], MappingSource.CODE)


def _found(shown: str | None, account: BookAccount, source: MappingSource) -> AccountMapping:
    outcome = MappingOutcome.PLACEHOLDER if account.placeholder else MappingOutcome.RESOLVED
    return AccountMapping(shown, outcome, account=account, source=source)


def resolve_named(name: str | None, accounts: BookAccounts) -> AccountMapping:
    """Resolve the account the user named for a format with no account column (FR-021).

    Raises DataError when no account is named, or it is not in the book or is a placeholder.
    """
    if name is None:
        message = "this format has no account column; name the GnuCash account"
    else:
        account = accounts.by_full_name(name)
        if account is not None and not account.placeholder:
            return AccountMapping(
                None, MappingOutcome.RESOLVED, account=account, source=MappingSource.NAMED
            )
        message = (
            f'"{name}" is not an account in the book'
            if account is None
            else f'"{name}" is a placeholder account that cannot hold transactions'
        )
    raise DataError([Problem(message, field=ACCOUNT_OPTION)])
