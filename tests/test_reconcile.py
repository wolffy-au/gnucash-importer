"""Per-account reconciliation against bank opening/closing balances (US3, US5)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from gnucash_importer.duplicate import BANK_ID_MATCH_REASON
from gnucash_importer.models import (
    BookAccount,
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationStatus,
)
from gnucash_importer.reconcile import reconcile_account, reconciled_balance, tool_imported_matches

ACCOUNT = BookAccount(
    guid="acc-1",
    full_name="Assets:Bank:Everyday",
    account_type="BANK",
    code="000-111 222333",
    placeholder=False,
)
OTHER_ACCOUNT = BookAccount(
    guid="acc-2",
    full_name="Assets:Bank:Savings",
    account_type="BANK",
    code="000-999 888777",
    placeholder=False,
)

EXPORT_START = date(2026, 1, 1)
EXPORT_END = date(2026, 1, 31)


def _account() -> BookAccount:
    return ACCOUNT


def _existing(
    *,
    guid: str,
    when: date,
    amount: Decimal,
    account_guid: str = ACCOUNT.guid,
    description: str = "Opening",
) -> ExistingTransaction:
    return ExistingTransaction(
        guid=guid,
        date=when,
        description=description,
        splits=(
            ExistingSplit(
                guid=f"split-{guid}",
                account_guid=account_guid,
                amount=amount,
                reconciled_state="n",
                reconciled_date=None,
                online_id=None,
            ),
        ),
    )


def _split(
    *,
    guid: str,
    account_guid: str = ACCOUNT.guid,
    amount: Decimal = Decimal("-20.00"),
    reconciled_state: str = "n",
    reconciled_date: date | None = None,
    online_id: str | None = None,
) -> ExistingSplit:
    return ExistingSplit(
        guid=guid,
        account_guid=account_guid,
        amount=amount,
        reconciled_state=reconciled_state,
        reconciled_date=reconciled_date,
        online_id=online_id,
    )


def _row(
    *,
    account: BookAccount = ACCOUNT,
    when: date = date(2026, 1, 15),
    amount: Decimal = Decimal("-20.00"),
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4="2333",
        date=when,
        amount=amount,
        narrative="Coffee Shop",
        bank_category=None,
        bank_id=None,
        balance_after=None,
        format_name="test",
        source_file=Path("export.csv"),
        source_line=2,
    )


# --- T027: agreement and exact per-account difference -----------------------


def test_agreement_when_book_plus_new_rows_matches_bank_closing_balance() -> None:
    account = _account()
    existing = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("80.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert result.status is ReconciliationStatus.AGREE
    assert result.difference == Decimal("0")
    assert result.opening_book == Decimal("100.00")
    assert result.closing_book == Decimal("80.00")


def test_mismatch_reports_exact_signed_difference() -> None:
    account = _account()
    existing = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("75.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    # closing_book (80.00) - closing_bank (75.00) = 5.00
    assert result.status is ReconciliationStatus.MISMATCH
    assert result.difference == Decimal("5.00")


# --- T028: opening vs closing / preexisting-mismatch separation -------------


def test_preexisting_mismatch_with_no_introduced_difference() -> None:
    account = _account()
    # Book already had 90.00 before the window started, bank says 100.00: preexisting -10.00.
    existing = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("90.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("80.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert result.preexisting_difference == Decimal("-10.00")
    assert result.difference == Decimal("-10.00")
    assert result.introduced_difference == Decimal("0")
    assert result.introduced_difference == result.difference - result.preexisting_difference


def test_import_introduces_difference_with_no_preexisting_mismatch() -> None:
    account = _account()
    existing = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("85.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert result.preexisting_difference == Decimal("0")
    # closing_book (80.00) - closing_bank (85.00) = -5.00
    assert result.difference == Decimal("-5.00")
    assert result.introduced_difference == result.difference
    assert result.introduced_difference == result.difference - result.preexisting_difference


# --- T029: transactions dated after export_end_date are excluded -----------


def test_transaction_after_export_end_date_does_not_affect_book_balances() -> None:
    account = _account()
    existing_base = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    baseline = reconcile_account(
        account,
        existing_base,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("80.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    # If this late transaction were wrongly included in closing_book, closing_book
    # would become 580.00 instead of 80.00 and the result would no longer agree.
    existing_with_late = existing_base + (
        _existing(
            guid="t2",
            when=date(2026, 2, 5),
            amount=Decimal("500.00"),
        ),
    )

    with_late = reconcile_account(
        account,
        existing_with_late,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("80.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert with_late == baseline
    assert with_late.status is ReconciliationStatus.AGREE
    assert with_late.closing_book == Decimal("80.00")
    assert with_late.opening_book == Decimal("100.00")


# --- T030: unavailable reconciliation with no balance column ----------------


def test_unavailable_when_bank_balances_are_none() -> None:
    account = _account()
    existing = (_existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),)
    incoming = (_row(amount=Decimal("-20.00")),)

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=None,
        closing_bank=None,
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert result.status is ReconciliationStatus.UNAVAILABLE
    assert result.difference is None
    assert result.preexisting_difference is None
    assert result.introduced_difference is None
    # Book-side balances are still computed even without a bank balance to compare against.
    assert result.opening_book == Decimal("100.00")
    assert result.closing_book == Decimal("80.00")


# --- Scoping: splits belonging to a different account are excluded ----------


def test_splits_for_a_different_account_are_excluded_from_book_balances() -> None:
    account = _account()
    existing = (
        _existing(guid="t1", when=date(2025, 12, 20), amount=Decimal("100.00")),
        _existing(
            guid="t2",
            when=date(2025, 12, 21),
            amount=Decimal("9000.00"),
            account_guid=OTHER_ACCOUNT.guid,
        ),
    )
    incoming = (
        _row(amount=Decimal("-20.00")),
        _row(account=OTHER_ACCOUNT, amount=Decimal("-5000.00")),
    )

    result = reconcile_account(
        account,
        existing,
        incoming,
        opening_bank=Decimal("100.00"),
        closing_bank=Decimal("80.00"),
        export_start_date=EXPORT_START,
        export_end_date=EXPORT_END,
    )

    assert result.opening_book == Decimal("100.00")
    assert result.closing_book == Decimal("80.00")
    assert result.status is ReconciliationStatus.AGREE


# --- T044: no reconciled marking for mismatched accounts --------------------


def test_reconciled_balance_disagrees_with_bank_closing_balance_blocks_marking() -> None:
    """FR-024: the caller compares `reconciled_balance` against the bank's closing balance
    before `--apply` may mark anything reconciled. Here the book's already-reconciled split
    plus the one candidate about to be marked do not add up to the bank's figure, so the
    caller would correctly refuse to mark (that refusal itself lives in cli.py, not here)."""
    account = _account()
    existing = (
        ExistingTransaction(
            guid="t1",
            date=date(2026, 1, 10),
            description="Unreconciled opening",
            splits=(_split(guid="s1", amount=Decimal("100.00"), reconciled_state="n"),),
        ),
    )
    about_to_mark = (_split(guid="s2", amount=Decimal("-20.00"), reconciled_state="n"),)
    bank_closing_balance = Decimal("80.00")

    balance = reconciled_balance(existing, account, about_to_mark)

    assert balance == Decimal("-20.00")
    assert balance != bank_closing_balance


# --- T045: possible duplicates are never marked reconciled ------------------


def test_tool_imported_matches_excludes_possible_duplicates_and_non_bank_id_matches() -> None:
    """D-004/FR-007: only a `DUPLICATE` matched by bank transaction id is ever offered for
    reconciled marking. A `POSSIBLE_DUPLICATE` and an amount/date/description `DUPLICATE`
    (which could be a hand-entered split that merely coincides) are both excluded."""
    possible_split = _split(guid="possible-1", amount=Decimal("-20.00"))
    possible = DuplicateResult(
        DuplicateClassification.POSSIBLE_DUPLICATE,
        _row(amount=Decimal("-20.00")),
        (possible_split,),
        "amount and date match but description differs",
    )
    hand_entered_split = _split(guid="hand-1", amount=Decimal("-15.00"))
    amount_date_description_match = DuplicateResult(
        DuplicateClassification.DUPLICATE,
        _row(amount=Decimal("-15.00")),
        (hand_entered_split,),
        "matched account split by amount, date and description",
    )

    matches = tool_imported_matches((possible, amount_date_description_match))

    assert matches == ()


# --- T046: ExistingSplit.reconciled_state/reconciled_date candidates --------


def test_tool_imported_matches_returns_bank_id_matches_regardless_of_current_state() -> None:
    """data-model.md: a bank-id `DUPLICATE` match's `ExistingSplit` is correctly identified as
    a reconciliation candidate by `tool_imported_matches`. The actual mutation of
    `reconciled_state`/`reconciled_date` happens later, in `import_write.mark_imported_reconciled`
    (tested elsewhere) -- this function only selects candidates, so an already-reconciled split
    is still returned; whether to skip it again is a caller concern."""
    unreconciled_split = _split(
        guid="bank-1", amount=Decimal("-20.00"), reconciled_state="n", reconciled_date=None
    )
    unreconciled_match = DuplicateResult(
        DuplicateClassification.DUPLICATE,
        _row(amount=Decimal("-20.00")),
        (unreconciled_split,),
        BANK_ID_MATCH_REASON,
    )
    already_reconciled_split = _split(
        guid="bank-2",
        amount=Decimal("-30.00"),
        reconciled_state="y",
        reconciled_date=date(2026, 1, 20),
    )
    already_reconciled_match = DuplicateResult(
        DuplicateClassification.DUPLICATE,
        _row(amount=Decimal("-30.00")),
        (already_reconciled_split,),
        BANK_ID_MATCH_REASON,
    )

    matches = tool_imported_matches((unreconciled_match, already_reconciled_match))

    assert matches == (unreconciled_split, already_reconciled_split)


# --- T047: existing hand-entered splits remain unchanged under option B ----


def test_reconciled_balance_excludes_a_different_account_and_scopes_to_about_to_mark() -> None:
    """Option B (D-004): `reconciled_balance` never pulls in a hand-entered split just because
    it happens to be reconciled -- only this account's already-reconciled splits, plus exactly
    the splits passed as `about_to_mark`, contribute."""
    other_account_reconciled_split = _split(
        guid="other-1",
        account_guid=OTHER_ACCOUNT.guid,
        amount=Decimal("9000.00"),
        reconciled_state="y",
        reconciled_date=date(2026, 1, 5),
    )
    same_account_already_reconciled = _split(
        guid="same-1",
        amount=Decimal("50.00"),
        reconciled_state="y",
        reconciled_date=date(2026, 1, 6),
    )
    same_account_not_about_to_mark = _split(
        guid="same-2",
        amount=Decimal("1000.00"),
        reconciled_state="n",
        reconciled_date=None,
    )
    existing = (
        ExistingTransaction(
            guid="t1",
            date=date(2026, 1, 5),
            description="Other account, hand-entered, reconciled",
            splits=(other_account_reconciled_split,),
        ),
        ExistingTransaction(
            guid="t2",
            date=date(2026, 1, 6),
            description="Same account, hand-entered, already reconciled",
            splits=(same_account_already_reconciled,),
        ),
        ExistingTransaction(
            guid="t3",
            date=date(2026, 1, 7),
            description="Same account, hand-entered, unreconciled, not about to mark",
            splits=(same_account_not_about_to_mark,),
        ),
    )
    about_to_mark = (_split(guid="about-1", amount=Decimal("-20.00"), reconciled_state="n"),)

    balance = reconciled_balance(existing, ACCOUNT, about_to_mark)

    # Counted: same_account_already_reconciled (50.00, already "y") + about_to_mark (-20.00).
    # Excluded: other_account_reconciled_split (different account) and
    # same_account_not_about_to_mark (not "y" and not passed as about_to_mark).
    assert balance == Decimal("30.00")
