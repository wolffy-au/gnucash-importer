"""Per-account reconciliation for proposed GnuCash imports.

INCOMPLETE (tracked for the User Story 3 task, not fixed here): `opening_book` is never
actually computed from `existing` and stays zero; FR-009 requires both an opening and a
closing book balance at the export window's edges, not just a closing one.
"""

from datetime import date
from decimal import Decimal

from gnucash_importer.models import (
    BookAccount,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationResult,
)

UNAVAILABLE = "UNAVAILABLE"
AGREE = "AGREE"
MISMATCH = "MISMATCH"


def reconcile_account(
    account: BookAccount,
    existing: tuple[ExistingTransaction, ...],
    incoming: tuple[ImportedTransaction, ...],
    *,
    opening_bank: Decimal | None,
    closing_bank: Decimal | None,
    export_end_date: date,
) -> ReconciliationResult:
    """Reconcile one mapped account against the export window."""
    opening_book = Decimal("0")
    closing_book = Decimal("0")
    for transaction in existing:
        for split in transaction.splits:
            if split.account_guid != account.guid:
                continue
            if transaction.date <= export_end_date:
                closing_book += split.amount

    for row in incoming:
        if row.account.guid == account.guid:
            closing_book += row.amount

    if opening_bank is None or closing_bank is None:
        status = UNAVAILABLE
        difference = None
    else:
        difference = closing_book - closing_bank
        status = AGREE if difference == 0 else MISMATCH

    preexisting = (
        sum(
            (
                split.amount
                for transaction in existing
                for split in transaction.splits
                if split.account_guid == account.guid and transaction.date <= export_end_date
            ),
            Decimal("0"),
        )
        - (closing_bank or Decimal("0"))
        if closing_bank is not None
        else None
    )
    introduced = (
        sum(
            (row.amount for row in incoming if row.account.guid == account.guid),
            Decimal("0"),
        )
        if closing_bank is not None
        else None
    )
    return ReconciliationResult(
        account=account,
        opening_book=opening_book,
        opening_bank=opening_bank,
        closing_book=closing_book,
        closing_bank=closing_bank,
        difference=difference,
        preexisting_difference=preexisting,
        introduced_difference=introduced,
        status=status,
    )
