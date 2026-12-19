"""Per-account reconciliation for proposed GnuCash imports.

Two book snapshots are compared against the bank's own opening and closing balances
(data-model.md `ReconciliationResult`):

- `opening_book`/`opening_bank`: the book's and the bank's balance just before the export
  window starts, neither touched by the proposed new rows. A mismatch here existed before
  this import (FR-011, D-003) and is reported as `preexisting_difference`.
- `closing_book`/`closing_bank`: the book's balance at the export's final date, plus the
  proposed new rows (FR-009's "book-plus-new-row balance"), against the bank's balance at
  that same date. Its mismatch is `difference`, the one FR-010/FR-011 blocks `--apply` on.

`introduced_difference` is how much worse (or better) the import's own rows make the account:
`difference - preexisting_difference`. Per FR-011, apply may proceed when this is zero even
if `preexisting_difference` is not.
"""

from collections.abc import Sequence
from datetime import date
from decimal import Decimal

from gnucash_importer.duplicate import BANK_ID_MATCH_REASON
from gnucash_importer.models import (
    BookAccount,
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationResult,
    ReconciliationStatus,
)


def _book_balance(
    existing: Sequence[ExistingTransaction],
    account: BookAccount,
    *,
    before: date | None,
    through: date | None,
) -> Decimal:
    """Sum this account's existing splits dated strictly before `before`, or up to `through`.

    Exactly one of `before`/`through` is given. Transactions dated after the export window's
    final date never contribute to either snapshot (spec.md User Story 3, Acceptance Scenario 3).
    """
    total = Decimal("0")
    for transaction in existing:
        if before is not None and transaction.date >= before:
            continue
        if through is not None and transaction.date > through:
            continue
        for split in transaction.splits:
            if split.account_guid == account.guid:
                total += split.amount
    return total


def reconcile_account(
    account: BookAccount,
    existing: Sequence[ExistingTransaction],
    incoming: Sequence[ImportedTransaction],
    *,
    opening_bank: Decimal | None,
    closing_bank: Decimal | None,
    export_start_date: date,
    export_end_date: date,
) -> ReconciliationResult:
    """Reconcile one mapped account against the export window."""
    opening_book = _book_balance(existing, account, before=export_start_date, through=None)
    closing_book_only = _book_balance(existing, account, before=None, through=export_end_date)
    new_rows_total = sum(
        (row.amount for row in incoming if row.account.guid == account.guid), Decimal("0")
    )
    closing_book = closing_book_only + new_rows_total

    if opening_bank is None or closing_bank is None:
        return ReconciliationResult(
            account=account,
            opening_book=opening_book,
            opening_bank=opening_bank,
            closing_book=closing_book,
            closing_bank=closing_bank,
            difference=None,
            preexisting_difference=None,
            introduced_difference=None,
            status=ReconciliationStatus.UNAVAILABLE,
        )
    difference = closing_book - closing_bank
    preexisting_difference = opening_book - opening_bank
    introduced_difference = difference - preexisting_difference
    status = ReconciliationStatus.AGREE if difference == 0 else ReconciliationStatus.MISMATCH
    return ReconciliationResult(
        account=account,
        opening_book=opening_book,
        opening_bank=opening_bank,
        closing_book=closing_book,
        closing_bank=closing_bank,
        difference=difference,
        preexisting_difference=preexisting_difference,
        introduced_difference=introduced_difference,
        status=status,
    )


def tool_imported_matches(duplicates: Sequence[DuplicateResult]) -> tuple[ExistingSplit, ...]:
    """Splits eligible for reconciled marking under option B (D-004, FR-007): never amend an
    existing hand-entered split's reconciled state or date.

    A bank transaction id match on `online_id` is the only case a split is reliably known to
    be one this tool (or GnuCash's own bank import) wrote, rather than a hand-entered split
    that merely happens to share its amount, date and description with an incoming row.
    """
    return tuple(
        result.matched_splits[0]
        for result in duplicates
        if result.classification is DuplicateClassification.DUPLICATE
        and result.matched_splits
        and result.reason == BANK_ID_MATCH_REASON
    )


def reconciled_balance(
    existing: Sequence[ExistingTransaction],
    account: BookAccount,
    about_to_mark: Sequence[ExistingSplit],
) -> Decimal:
    """The account's already-reconciled balance, plus splits about to be marked (FR-024)."""
    already = sum(
        (
            split.amount
            for transaction in existing
            for split in transaction.splits
            if split.account_guid == account.guid and split.reconciled_state == "y"
        ),
        Decimal("0"),
    )
    return already + sum((split.amount for split in about_to_mark), Decimal("0"))
