"""Records shared across the importer: book accounts and imported transactions."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from typing import Literal

# Fallback commodity for an account whose own <act:commodity> could not be read; matches
# GnuCash's own default for a book with no commodity set yet.
DEFAULT_CURRENCY: tuple[str, str] = ("CURRENCY", "AUD")


@dataclass(frozen=True, slots=True)
class BookAccount:
    """Read-only snapshot of one GnuCash account.

    `online_id` identifies the bank account itself (set by GnuCash's own OFX/AqBanking
    importers) and may contain the full bank account number: treat it like one, never
    shown or logged beyond its last 4 characters (FR-013 of the parser spec).
    """

    guid: str
    full_name: str  # colon-joined path without the root, e.g. "Assets:Bank:Everyday"
    account_type: str  # GnuCash type: BANK, CREDIT, LIABILITY, ...
    code: str | None  # as stored, separators included
    placeholder: bool
    online_id: str | None = None
    commodity: tuple[str, str] = DEFAULT_CURRENCY  # (cmdty:space, cmdty:id)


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


@dataclass(frozen=True, slots=True)
class ExistingSplit:
    """One split read from a GnuCash book."""

    guid: str
    account_guid: str
    amount: Decimal
    reconciled_state: str
    reconciled_date: date | None
    online_id: str | None


@dataclass(frozen=True, slots=True)
class ExistingTransaction:
    """One transaction read from a GnuCash book."""

    guid: str
    date: date
    description: str
    splits: tuple[ExistingSplit, ...]


class DuplicateClassification(StrEnum):
    """Whether an incoming row is new, duplicate, possible duplicate or an amount mismatch."""

    NEW = "NEW"
    DUPLICATE = "DUPLICATE"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"


@dataclass(frozen=True, slots=True)
class DuplicateResult:
    """Count-aware result for one incoming transaction."""

    classification: DuplicateClassification
    incoming: ImportedTransaction
    matched_splits: tuple[ExistingSplit, ...] = ()
    reason: str = ""
    matched_transaction_guid: str | None = None  # set only for AMOUNT_MISMATCH


class ReconciliationStatus(StrEnum):
    """Whether a reconciled account agrees with the bank, mismatches, or cannot be checked."""

    AGREE = "AGREE"
    MISMATCH = "MISMATCH"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    """Opening and closing reconciliation for one account."""

    account: BookAccount
    opening_book: Decimal
    opening_bank: Decimal | None
    closing_book: Decimal
    closing_bank: Decimal | None
    difference: Decimal | None
    preexisting_difference: Decimal | None
    introduced_difference: Decimal | None
    status: ReconciliationStatus


@dataclass(frozen=True, slots=True)
class CategoryRule:
    """One rule from the rules file, resolved against the book (research.md D-003)."""

    pattern: str  # case-insensitive substring to match against a row's narrative (D-004)
    target_account: BookAccount


@dataclass(frozen=True, slots=True)
class BayesMatch:
    """What the combined-evidence Bayesian classifier decided for one row (research.md D-004)."""

    target_account: BookAccount
    score: int
    runner_up_score: int  # the second-highest candidate's score, or 0 if none


@dataclass(frozen=True, slots=True)
class CategorisationOutcome:
    """What happened when the rules file was applied to one row not claimed by a transfer."""

    row: ImportedTransaction
    matched_rule: CategoryRule | None  # None means no rule matched (FR-012)
    target_account_guid: str  # the rule's account guid, or the book's Imbalance guid
    # None when a rule already matched (FR-006), the method is disabled (FR-008), or no
    # account met the margin (FR-005); never set alongside matched_rule (research.md D-007).
    bayes_match: BayesMatch | None = None


RetrospectiveOutcomeKind = Literal["correct", "wrong", "declined", "not_comparable"]


@dataclass(frozen=True, slots=True)
class RetrospectiveOutcome:
    """One historical transaction's result from `bayes-accuracy` (FR-009..FR-011, FR-013)."""

    transaction: ExistingTransaction
    actual_account_guid: str | None  # None when originally posted to Imbalance (FR-013)
    proposed: BayesMatch | None  # leave-one-out classifier result (research.md D-008)
    outcome: RetrospectiveOutcomeKind


@dataclass(frozen=True, slots=True)
class RetrospectiveReport:
    """The rolled-up result of one `bayes-accuracy` run (FR-009, FR-011)."""

    outcomes: tuple[RetrospectiveOutcome, ...]
    evaluated_count: int
    attempted_count: int
    correct_count: int
    wrong_count: int
    declined_count: int
    not_comparable_count: int
    too_little_history: bool


@dataclass(frozen=True, slots=True)
class TransferPair:
    """Two rows recognised as the two legs of one transfer (FR-001, FR-002)."""

    row_a: ImportedTransaction
    row_b: ImportedTransaction  # opposite sign, equal magnitude, different account, within 3 days


@dataclass(frozen=True, slots=True)
class TransferPairingResult:
    """The outcome of running transfer.find_transfer_pairs() over one run's NEW rows."""

    pairs: tuple[TransferPair, ...] = ()
    ambiguous: tuple[ImportedTransaction, ...] = ()  # >1 equally valid candidate (FR-003)


@dataclass(frozen=True, slots=True)
class ImportBatch:
    """The source and target set of one import attempt."""

    exports: tuple[Path, ...]
    new_rows: tuple[ImportedTransaction, ...]
    accepted_possible_duplicates: tuple[ImportedTransaction, ...] = ()
    # Imbalance-routed/plain rows written this run, in write order (transfer_pairs and
    # categorisations below cover the rest of what the run wrote).
    transactions: tuple[ImportedTransaction, ...] = ()
    corrections: tuple[DuplicateResult, ...] = ()  # AMOUNT_MISMATCH results resolved this run
    transfer_pairs: tuple[TransferPair, ...] = ()  # pairs written this run
    categorisations: tuple[CategorisationOutcome, ...] = ()  # every non-paired row's outcome
    backup_path: Path | None = None  # the original book's backup; None when nothing was written


@dataclass(frozen=True, slots=True)
class WriteDecision:
    """Evidence for the selected GnuCash write implementation."""

    implementation: str
    plain_round_trip: bool
    gzip_round_trip: bool
    unrelated_data_changed: bool
    gnucash_check_repair: bool
    dependency_state: str
