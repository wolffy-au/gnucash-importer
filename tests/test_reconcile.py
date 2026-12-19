"""Per-account reconciliation against bank opening/closing balances (US3)."""

from datetime import date
from decimal import Decimal
from pathlib import Path

from gnucash_importer.models import (
    BookAccount,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationStatus,
)
from gnucash_importer.reconcile import reconcile_account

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
