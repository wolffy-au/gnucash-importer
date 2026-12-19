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


def normalise_description(value: str) -> str:
    """Normalise a transaction description for amount/date/description matching."""
    return " ".join(re.findall(r"[a-z0-9]+", value.casefold()))


def detect_duplicates(
    incoming: Sequence[ImportedTransaction],
    existing: Sequence[ExistingTransaction],
) -> tuple[DuplicateResult, ...]:
    """Classify incoming rows while consuming each existing split at most once."""
    available = [(split, transaction) for transaction in existing for split in transaction.splits]
    consumed: set[str] = set()
    results: list[DuplicateResult] = []
    for row in incoming:
        matched: ExistingSplit | None = None
        for split, _transaction in available:
            if split.guid in consumed or split.account_guid != row.account.guid:
                continue
            if (
                row.bank_id is not None
                and split.online_id is not None
                and row.bank_id == split.online_id
            ):
                matched = split
                break
        if matched is not None:
            consumed.add(matched.guid)
            results.append(
                DuplicateResult(
                    DuplicateClassification.DUPLICATE,
                    row,
                    (matched,),
                    BANK_ID_MATCH_REASON,
                )
            )
            continue

        possible: ExistingSplit | None = None
        for split, transaction in available:
            if split.guid in consumed or split.account_guid != row.account.guid:
                continue
            if split.amount != row.amount:
                continue
            if abs(transaction.date - row.date) > timedelta(days=POSSIBLE_DUPLICATE_DAYS):
                continue
            if normalise_description(transaction.description) == normalise_description(
                row.narrative
            ):
                matched = split
                break
            possible = split
        if matched is not None:
            consumed.add(matched.guid)
            results.append(
                DuplicateResult(
                    DuplicateClassification.DUPLICATE,
                    row,
                    (matched,),
                    "matched account split by amount, date and description",
                )
            )
        elif possible is not None:
            results.append(
                DuplicateResult(
                    DuplicateClassification.POSSIBLE_DUPLICATE,
                    row,
                    (possible,),
                    "amount and date match but description differs",
                )
            )
        else:
            results.append(DuplicateResult(DuplicateClassification.NEW, row))
    return tuple(results)


find_duplicates = detect_duplicates
