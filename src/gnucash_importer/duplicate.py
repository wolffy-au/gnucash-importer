"""Count-aware duplicate detection against splits in an existing GnuCash book."""

import re
from collections.abc import Sequence
from datetime import timedelta

from gnucash_importer.models import (
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
)

POSSIBLE_DUPLICATE_DAYS = 3
BANK_ID_MATCH_REASON = "matched account split by bank transaction id"
CROSS_ACCOUNT_BANK_ID_REASON = (
    "bank transaction id matches a split in a different account; check the account mapping"
)


def normalise_description(value: str) -> str:
    """Normalise a transaction description for amount/date/description matching."""
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def _available_splits(
    existing: Sequence[ExistingTransaction],
) -> list[tuple[ExistingSplit, ExistingTransaction]]:
    return [(split, transaction) for transaction in existing for split in transaction.splits]


def _is_unconsumed_account_split(
    split: ExistingSplit,
    row: ImportedTransaction,
    consumed: set[str],
) -> bool:
    return split.guid not in consumed and split.account_guid == row.account.guid


def _find_bank_id_match(
    row: ImportedTransaction,
    available: Sequence[tuple[ExistingSplit, ExistingTransaction]],
    consumed: set[str],
) -> ExistingSplit | None:
    if row.bank_id is None:
        return None
    for split, _transaction in available:
        if not _is_unconsumed_account_split(split, row, consumed):
            continue
        if split.online_id is not None and row.bank_id == split.online_id:
            return split
    return None


def _find_cross_account_bank_id_match(
    row: ImportedTransaction,
    available: Sequence[tuple[ExistingSplit, ExistingTransaction]],
    consumed: set[str],
) -> ExistingSplit | None:
    """A split elsewhere in the book whose `online_id` matches this row's bank id.

    Only ever considered after `_find_bank_id_match` has already failed to match within the
    row's own account: a probable account-mapping mistake (the row belongs to a different
    account than the one it was mapped to), reported but never auto-corrected.
    """
    if row.bank_id is None:
        return None
    for split, _transaction in available:
        if split.guid in consumed or split.account_guid == row.account.guid:
            continue
        if split.online_id is not None and row.bank_id == split.online_id:
            return split
    return None


def _find_amount_date_description_matches(
    row: ImportedTransaction,
    available: Sequence[tuple[ExistingSplit, ExistingTransaction]],
    consumed: set[str],
) -> tuple[ExistingSplit | None, ExistingSplit | None]:
    exact_match: ExistingSplit | None = None
    possible_match: ExistingSplit | None = None
    row_description = normalise_description(row.narrative)

    for split, transaction in available:
        if not _is_unconsumed_account_split(split, row, consumed):
            continue
        if split.amount != row.amount:
            continue
        if abs(transaction.date - row.date) > timedelta(days=POSSIBLE_DUPLICATE_DAYS):
            continue
        if normalise_description(transaction.description) == row_description:
            exact_match = split
            break
        possible_match = split

    return exact_match, possible_match


def _duplicate_result(
    row: ImportedTransaction,
    split: ExistingSplit,
    reason: str,
) -> DuplicateResult:
    return DuplicateResult(DuplicateClassification.DUPLICATE, row, (split,), reason)


def _find_amount_mismatch_match(
    row: ImportedTransaction,
    available: Sequence[tuple[ExistingSplit, ExistingTransaction]],
    consumed: set[str],
) -> tuple[ExistingSplit, ExistingTransaction] | None:
    """An unconsumed, `online_id`-free split matching date+description but not amount (FR-001).

    Checked only after the bank-id and amount+date+description exact/possible tiers have
    already failed to match (data-model.md `DuplicateClassification` precedence). A split
    already carrying an `online_id` is never a candidate here (FR-006): it is reliably known
    to be a prior tool or bank-import write, so a wrong amount there is out of scope.
    """
    row_description = normalise_description(row.narrative)
    for split, transaction in available:
        if not _is_unconsumed_account_split(split, row, consumed):
            continue
        if split.online_id is not None:
            continue
        if split.amount == row.amount:
            continue
        if abs(transaction.date - row.date) > timedelta(days=POSSIBLE_DUPLICATE_DAYS):
            continue
        if normalise_description(transaction.description) == row_description:
            return split, transaction
    return None


def _classify_row(
    row: ImportedTransaction,
    available: Sequence[tuple[ExistingSplit, ExistingTransaction]],
    consumed: set[str],
) -> DuplicateResult:
    bank_id_match = _find_bank_id_match(row, available, consumed)
    if bank_id_match is not None:
        return _duplicate_result(row, bank_id_match, BANK_ID_MATCH_REASON)

    exact_match, possible_match = _find_amount_date_description_matches(row, available, consumed)
    if exact_match is not None:
        return _duplicate_result(
            row, exact_match, "matched account split by amount, date and description"
        )
    if possible_match is not None:
        return DuplicateResult(
            DuplicateClassification.POSSIBLE_DUPLICATE,
            row,
            (possible_match,),
            "amount and date match but description differs",
        )
    amount_mismatch_match = _find_amount_mismatch_match(row, available, consumed)
    if amount_mismatch_match is not None:
        split, transaction = amount_mismatch_match
        return DuplicateResult(
            DuplicateClassification.AMOUNT_MISMATCH,
            row,
            (split,),
            "matched account split by date and description but amount differs",
            matched_transaction_guid=transaction.guid,
        )
    cross_account_match = _find_cross_account_bank_id_match(row, available, consumed)
    if cross_account_match is not None:
        return DuplicateResult(
            DuplicateClassification.NEW,
            row,
            (cross_account_match,),
            CROSS_ACCOUNT_BANK_ID_REASON,
        )
    return DuplicateResult(DuplicateClassification.NEW, row)


def detect_duplicates(
    incoming: Sequence[ImportedTransaction],
    existing: Sequence[ExistingTransaction],
) -> tuple[DuplicateResult, ...]:
    """Classify incoming rows while consuming each existing split at most once."""
    available = _available_splits(existing)
    consumed: set[str] = set()
    results: list[DuplicateResult] = []
    for row in incoming:
        result = _classify_row(row, available, consumed)
        if result.classification in (
            DuplicateClassification.DUPLICATE,
            DuplicateClassification.AMOUNT_MISMATCH,
        ):
            consumed.add(result.matched_splits[0].guid)
        results.append(result)
    return tuple(results)


find_duplicates = detect_duplicates
