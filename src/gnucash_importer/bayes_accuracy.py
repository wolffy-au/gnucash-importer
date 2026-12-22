"""Retrospective accuracy check for the combined-evidence Bayesian classifier (FR-009..FR-011,
FR-013; research.md D-008).

Evaluates every already-categorised transaction in the book against the classifier, using
leave-one-out: the transaction's own contribution is removed from the cleaned Bayesian
history before scoring it, and restored afterwards, so a transaction is never "classified"
partly from its own evidence. `import`'s own cleaned history (built fresh each run from the
book's current state) is never touched by this adjustment.
"""

from collections.abc import Mapping
from datetime import date
from pathlib import Path

from gnucash_importer.bayes_classifier import classify
from gnucash_importer.bayes_cleanup import clean
from gnucash_importer.book import (
    BookAccounts,
    load_bayes_data,
    load_book_accounts,
    load_existing_transactions,
)
from gnucash_importer.models import (
    BayesMatch,
    ExistingTransaction,
    RetrospectiveOutcome,
    RetrospectiveOutcomeKind,
    RetrospectiveReport,
)

MIN_MEANINGFUL_HISTORY = 100  # SC-001


def evaluate(book: Path) -> RetrospectiveReport:
    """Load the book's existing transactions and cleaned Bayesian history, then roll up
    every transaction's leave-one-out outcome into a `RetrospectiveReport`."""
    accounts = load_book_accounts(book)
    bayes = load_bayes_data(book)
    existing = load_existing_transactions(book)
    cleaned = clean(bayes, accounts, existing, date.today())
    outcomes = tuple(
        _evaluate_transaction(transaction, cleaned, accounts) for transaction in existing
    )
    return _roll_up(outcomes)


def _evaluate_transaction(
    transaction: ExistingTransaction,
    cleaned: Mapping[str, Mapping[str, int]],
    accounts: BookAccounts,
) -> RetrospectiveOutcome:
    actual_guid = _actual_account_guid(transaction, accounts)
    adjusted = _without_own_contribution(cleaned, transaction, actual_guid)
    proposed = classify(transaction.description, adjusted, accounts)
    outcome = _outcome_kind(proposed, actual_guid)
    return RetrospectiveOutcome(
        transaction=transaction,
        actual_account_guid=actual_guid,
        proposed=proposed,
        outcome=outcome,
    )


def _actual_account_guid(transaction: ExistingTransaction, accounts: BookAccounts) -> str | None:
    """The real bank-account split's counter-account, or None when it was Imbalance (FR-013)."""
    for split in transaction.splits:
        account = accounts.by_guid.get(split.account_guid)
        if account is not None and account.full_name.startswith("Imbalance"):
            return None
    for split in transaction.splits:
        account = accounts.by_guid.get(split.account_guid)
        if account is not None and account.account_type not in ("BANK", "CREDIT"):
            return split.account_guid
    return None


def _without_own_contribution(
    cleaned: Mapping[str, Mapping[str, int]],
    transaction: ExistingTransaction,
    actual_guid: str | None,
) -> dict[str, dict[str, int]]:
    if actual_guid is None:
        return {token: dict(targets) for token, targets in cleaned.items()}
    folded = transaction.description.casefold()
    adjusted: dict[str, dict[str, int]] = {}
    for token, targets in cleaned.items():
        targets = dict(targets)
        if token.casefold() in folded and actual_guid in targets:
            reduced = targets[actual_guid] - 1
            if reduced > 0:
                targets[actual_guid] = reduced
            else:
                del targets[actual_guid]
        if targets:
            adjusted[token] = targets
    return adjusted


def _outcome_kind(proposed: BayesMatch | None, actual_guid: str | None) -> RetrospectiveOutcomeKind:
    if proposed is None:
        return "declined" if actual_guid is not None else "not_comparable"
    return "correct" if proposed.target_account.guid == actual_guid else "wrong"


def _roll_up(outcomes: tuple[RetrospectiveOutcome, ...]) -> RetrospectiveReport:
    correct = sum(1 for o in outcomes if o.outcome == "correct")
    wrong = sum(1 for o in outcomes if o.outcome == "wrong")
    declined = sum(1 for o in outcomes if o.outcome == "declined")
    not_comparable = sum(1 for o in outcomes if o.outcome == "not_comparable")
    evaluated = len(outcomes)
    return RetrospectiveReport(
        outcomes=outcomes,
        evaluated_count=evaluated,
        attempted_count=correct + wrong,
        correct_count=correct,
        wrong_count=wrong,
        declined_count=declined,
        not_comparable_count=not_comparable,
        too_little_history=evaluated < MIN_MEANINGFUL_HISTORY,
    )
