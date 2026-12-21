"""Pair rows that are the two legs of one transfer between the user's own accounts.

Pure and book-free (research.md D-001, D-002): only ever sees rows duplicate.py has already
classified NEW for the current run. Whether one leg is already in the book is duplicate.py's
job, not this module's.
"""

from collections.abc import Sequence
from decimal import Decimal

from gnucash_importer.models import ImportedTransaction, TransferPair, TransferPairingResult

PAIRING_WINDOW_DAYS = 3


def _is_candidate(row: ImportedTransaction, other: ImportedTransaction) -> bool:
    return (
        row.amount == -other.amount
        and row.account.guid != other.account.guid
        and row.account.commodity == other.account.commodity
        and abs((row.date - other.date).days) <= PAIRING_WINDOW_DAYS
    )


def _pair(
    pending: list[ImportedTransaction], negative_index: int, positive_index: int
) -> TransferPair:
    """`row_a` is always the money-out (negative) leg, `.row_b` the money-in (positive) one."""
    return TransferPair(pending[negative_index], pending[positive_index])


def _sort_key(pending: list[ImportedTransaction], index: int) -> tuple[object, ...]:
    row = pending[index]
    return (row.date, str(row.source_file), row.source_line)


def _complete_bipartite_pairs(
    pending: list[ImportedTransaction],
    candidates: list[list[int]],
    negatives: list[int],
    positives: list[int],
) -> list[tuple[int, int]] | None:
    """Deterministic index pairing for a magnitude group that is fully interchangeable.

    When every negative-amount row in the group is a candidate of every positive-amount row
    (and the counts match), which specific row pairs with which cannot matter financially:
    two genuinely separate transfers of the same amount between the same two accounts on the
    same day are not ambiguous with each other (spec.md Edge Cases). Returns None when the
    group is not this fully-interchangeable shape, so the caller falls back to per-row
    mutual-exclusivity matching.
    """
    if not negatives or len(negatives) != len(positives):
        return None
    if not all(j in candidates[i] for i in negatives for j in positives):
        return None
    neg_sorted = sorted(negatives, key=lambda i: _sort_key(pending, i))
    pos_sorted = sorted(positives, key=lambda i: _sort_key(pending, i))
    return list(zip(neg_sorted, pos_sorted, strict=True))


def _build_candidates(pending: list[ImportedTransaction]) -> list[list[int]]:
    n = len(pending)
    return [
        [j for j in range(n) if j != i and _is_candidate(pending[i], pending[j])] for i in range(n)
    ]


def _group_by_magnitude(pending: list[ImportedTransaction]) -> dict[Decimal, list[int]]:
    groups: dict[Decimal, list[int]] = {}
    for i, row in enumerate(pending):
        groups.setdefault(abs(row.amount), []).append(i)
    return groups


def _pair_complete_groups(
    pending: list[ImportedTransaction],
    candidates: list[list[int]],
    groups: dict[Decimal, list[int]],
) -> tuple[list[TransferPair], set[int]]:
    """Pair every magnitude group that is fully interchangeable; see `_complete_bipartite_pairs`."""
    pairs: list[TransferPair] = []
    consumed: set[int] = set()
    for indices in groups.values():
        negatives = [i for i in indices if pending[i].amount < 0]
        positives = [i for i in indices if pending[i].amount > 0]
        found = _complete_bipartite_pairs(pending, candidates, negatives, positives)
        if found is None:
            continue
        for i, j in found:
            pairs.append(_pair(pending, i, j))
            consumed.update((i, j))
    return pairs, consumed


def _mutually_exclusive_partner(
    candidates: list[list[int]], consumed: set[int], i: int
) -> int | None:
    """The sole remaining candidate for row `i`, if `i` is also its sole remaining candidate."""
    remaining = [j for j in candidates[i] if j not in consumed]
    if len(remaining) != 1:
        return None
    j = remaining[0]
    if j in consumed:
        return None
    partner_remaining = [k for k in candidates[j] if k not in consumed]
    return j if partner_remaining == [i] else None


def _pair_unique_candidates(
    pending: list[ImportedTransaction], candidates: list[list[int]], consumed: set[int]
) -> list[TransferPair]:
    """Pair each remaining row with its sole remaining, mutually exclusive candidate."""
    pairs: list[TransferPair] = []
    for i in range(len(pending)):
        if i in consumed:
            continue
        j = _mutually_exclusive_partner(candidates, consumed, i)
        if j is None:
            continue
        negative_index, positive_index = (i, j) if pending[i].amount < 0 else (j, i)
        pairs.append(_pair(pending, negative_index, positive_index))
        consumed.update((i, j))
    return pairs


def find_transfer_pairs(rows: Sequence[ImportedTransaction]) -> TransferPairingResult:
    """Pair rows with exactly opposite amounts in two different accounts within 3 days.

    Count-aware (FR-004): each row pairs at most once. A row with more than one equally
    valid candidate is never guessed; it and every one of its candidates are reported
    ambiguous instead (FR-003), unless its whole magnitude group is fully interchangeable
    (`_complete_bipartite_pairs`).
    """
    pending = list(rows)
    n = len(pending)
    candidates = _build_candidates(pending)

    group_pairs, consumed = _pair_complete_groups(pending, candidates, _group_by_magnitude(pending))
    unique_pairs = _pair_unique_candidates(pending, candidates, consumed)
    pairs = group_pairs + unique_pairs

    ambiguous = tuple(
        pending[i]
        for i in range(n)
        if i not in consumed and any(j not in consumed for j in candidates[i])
    )
    return TransferPairingResult(pairs=tuple(pairs), ambiguous=ambiguous)
