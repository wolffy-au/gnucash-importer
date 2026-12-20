"""Count-aware duplicate detection against splits in an existing book (US2)."""

from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from gnucash_importer.duplicate import detect_duplicates
from gnucash_importer.models import (
    BookAccount,
    DuplicateClassification,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
)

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


def _row(
    *,
    account: BookAccount = ACCOUNT,
    last4: str | None = "2333",
    when: date = date(2026, 1, 10),
    amount: Decimal = Decimal("-12.34"),
    narrative: str = "Coffee Shop",
    bank_id: str | None = None,
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4=last4,
        date=when,
        amount=amount,
        narrative=narrative,
        bank_category=None,
        bank_id=bank_id,
        balance_after=None,
        format_name="test",
        source_file=Path("export.csv"),
        source_line=2,
    )


def _split(
    *,
    guid: str,
    account_guid: str = ACCOUNT.guid,
    amount: Decimal = Decimal("-12.34"),
    online_id: str | None = None,
) -> ExistingSplit:
    return ExistingSplit(
        guid=guid,
        account_guid=account_guid,
        amount=amount,
        reconciled_state="n",
        reconciled_date=None,
        online_id=online_id,
    )


def _transaction(
    *,
    guid: str,
    when: date = date(2026, 1, 10),
    description: str = "Coffee Shop",
    splits: tuple[ExistingSplit, ...],
) -> ExistingTransaction:
    return ExistingTransaction(guid=guid, date=when, description=description, splits=splits)


# --- T019: bank_id vs ExistingSplit.online_id takes precedence ---------------------------


def test_matching_bank_id_against_online_id_wins_classified_duplicate() -> None:
    """A bank_id match on online_id must win even when amount/date/description disagree."""
    row = _row(bank_id="txn-99", amount=Decimal("-50.00"), narrative="Something else entirely")
    split = _split(guid="s1", online_id="txn-99", amount=Decimal("-12.34"))
    existing = (
        _transaction(
            guid="t1",
            when=date(2020, 1, 1),
            description="Totally different",
            splits=(split,),
        ),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.DUPLICATE
    assert result.matched_splits == (split,)
    assert "bank transaction id" in result.reason


def test_bank_id_only_matches_when_both_sides_have_one() -> None:
    """No bank_id on the incoming row must fall through to amount/date/description matching."""
    row = _row(bank_id=None)
    split = _split(guid="s1", online_id="txn-99")
    existing = (_transaction(guid="t1", splits=(split,)),)

    (result,) = detect_duplicates((row,), existing)

    # Falls through to amount/date/description matching, which also matches here.
    assert result.classification is DuplicateClassification.DUPLICATE
    assert "amount, date and description" in result.reason


# --- issue #7: a bank_id matching a split in a different account is a probable mis-mapping -


def test_bank_id_matching_a_different_account_is_new_with_a_mismapping_reason() -> None:
    """A bank id that only matches elsewhere in the book is reported, not silently NEW."""
    row = _row(account=ACCOUNT, bank_id="txn-99", amount=Decimal("-50.00"), narrative="Unseen")
    other_account_split = _split(guid="s1", account_guid=OTHER_ACCOUNT.guid, online_id="txn-99")
    existing = (_transaction(guid="t1", splits=(other_account_split,)),)

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.NEW
    assert result.matched_splits == (other_account_split,)
    assert "different account" in result.reason


def test_bank_id_match_in_the_mapped_account_takes_precedence_over_cross_account() -> None:
    """A same-account bank_id match must win; the cross-account check is only a NEW fallback."""
    row = _row(account=ACCOUNT, bank_id="txn-99", amount=Decimal("-50.00"), narrative="Unseen")
    own_account_split = _split(guid="s1", account_guid=ACCOUNT.guid, online_id="txn-99")
    other_account_split = _split(guid="s2", account_guid=OTHER_ACCOUNT.guid, online_id="txn-99")
    existing = (_transaction(guid="t1", splits=(own_account_split, other_account_split)),)

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.DUPLICATE
    assert result.matched_splits == (own_account_split,)


# --- T020: split-level amount/date/description matching, scoped to account_guid -----------


def test_amount_date_description_match_without_bank_id_is_duplicate() -> None:
    row = _row(bank_id=None, amount=Decimal("-12.34"), narrative="Coffee Shop")
    split = _split(guid="s1", amount=Decimal("-12.34"))
    existing = (
        _transaction(
            guid="t1", when=date(2026, 1, 11), description="COFFEE SHOP!", splits=(split,)
        ),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.DUPLICATE
    assert result.matched_splits == (split,)


def test_exact_match_wins_over_an_earlier_possible_match() -> None:
    row = _row(bank_id=None, amount=Decimal("-12.34"), narrative="Coffee Shop")
    possible_split = _split(guid="s1", amount=Decimal("-12.34"))
    exact_split = _split(guid="s2", amount=Decimal("-12.34"))
    existing = (
        _transaction(guid="t1", description="Different Shop", splits=(possible_split,)),
        _transaction(guid="t2", description="Coffee Shop", splits=(exact_split,)),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.DUPLICATE
    assert result.matched_splits == (exact_split,)


def test_split_in_a_different_account_is_not_matched() -> None:
    """ExistingSplit.account_guid scopes matching to the same account as the incoming row.

    A split with identical amount/date/description but a different account_guid must not
    match, per FR-002 (compare against splits belonging to the mapped account).
    """
    row = _row(account=ACCOUNT, amount=Decimal("-12.34"), narrative="Coffee Shop")
    other_account_split = _split(
        guid="s1", account_guid=OTHER_ACCOUNT.guid, amount=Decimal("-12.34")
    )
    existing = (_transaction(guid="t1", splits=(other_account_split,)),)

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.NEW
    assert result.matched_splits == ()


# --- T021: count-aware repeated purchases ---------------------------------------------------


def test_two_identical_incoming_rows_against_two_identical_splits_are_both_duplicates() -> None:
    """Two real identical purchases, matched against two separate identical splits.

    Each incoming row must consume a distinct existing split (FR-005): neither should be
    dropped, and neither existing split should be matched twice.
    """
    row_a = _row(amount=Decimal("-5.00"), narrative="Lunch")
    row_b = _row(amount=Decimal("-5.00"), narrative="Lunch")
    split_a = _split(guid="s1", amount=Decimal("-5.00"))
    split_b = _split(guid="s2", amount=Decimal("-5.00"))
    existing = (
        _transaction(guid="t1", description="Lunch", splits=(split_a,)),
        _transaction(guid="t2", description="Lunch", splits=(split_b,)),
    )

    result_a, result_b = detect_duplicates((row_a, row_b), existing)

    assert result_a.classification is DuplicateClassification.DUPLICATE
    assert result_b.classification is DuplicateClassification.DUPLICATE
    matched_guids = {result_a.matched_splits[0].guid, result_b.matched_splits[0].guid}
    assert matched_guids == {"s1", "s2"}


def test_two_identical_incoming_rows_against_only_one_existing_split() -> None:
    """Regression: one existing split can only satisfy one of two identical incoming rows.

    Observed behaviour of the current implementation: the first row consumes the only
    matching split and is DUPLICATE; the second finds no unconsumed split left and is NEW.
    Neither may be silently dropped, and the single split must never back both rows.
    """
    row_a = _row(amount=Decimal("-5.00"), narrative="Lunch")
    row_b = _row(amount=Decimal("-5.00"), narrative="Lunch")
    split = _split(guid="s1", amount=Decimal("-5.00"))
    existing = (_transaction(guid="t1", description="Lunch", splits=(split,)),)

    result_a, result_b = detect_duplicates((row_a, row_b), existing)

    assert result_a.classification is DuplicateClassification.DUPLICATE
    assert result_a.matched_splits == (split,)
    assert result_b.classification is DuplicateClassification.NEW
    assert result_b.matched_splits == ()


# --- T022: the three-calendar-day possible-duplicate window --------------------------------


def test_amount_and_date_match_but_description_differs_within_window_is_possible_duplicate() -> (
    None
):
    row = _row(when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Some Shop")
    split = _split(guid="s1", amount=Decimal("-20.00"))
    existing = (
        _transaction(
            guid="t1", when=date(2026, 1, 12), description="A Different Shop", splits=(split,)
        ),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.POSSIBLE_DUPLICATE
    assert result.matched_splits == (split,)
    assert "description differs" in result.reason


def test_same_mismatch_outside_the_window_is_new_not_possible_duplicate() -> None:
    """More than 3 calendar days away, the same amount/description-mismatch case is NEW."""
    row = _row(when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Some Shop")
    split = _split(guid="s1", amount=Decimal("-20.00"))
    far_date = date(2026, 1, 10) + timedelta(days=4)
    existing = (
        _transaction(guid="t1", when=far_date, description="A Different Shop", splits=(split,)),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.NEW
    assert result.matched_splits == ()


def test_window_boundary_at_exactly_three_days_is_still_possible_duplicate() -> None:
    row = _row(when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Some Shop")
    split = _split(guid="s1", amount=Decimal("-20.00"))
    boundary_date = date(2026, 1, 10) + timedelta(days=3)
    existing = (
        _transaction(
            guid="t1", when=boundary_date, description="A Different Shop", splits=(split,)
        ),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.POSSIBLE_DUPLICATE


# --- T023: no match at all is NEW -----------------------------------------------------------


def test_no_match_at_all_is_new() -> None:
    row = _row(amount=Decimal("-99.99"), narrative="Unseen Purchase", bank_id=None)
    split = _split(guid="s1", amount=Decimal("-1.00"))
    existing = (_transaction(guid="t1", description="Something Else", splits=(split,)),)

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.NEW
    assert result.matched_splits == ()
    assert result.reason == ""


def test_no_existing_transactions_at_all_is_new() -> None:
    row = _row()

    (result,) = detect_duplicates((row,), ())

    assert result.classification is DuplicateClassification.NEW


# --- T003/T004/T005: AMOUNT_MISMATCH classification -----------------------------------------


def test_amount_mismatch_classification_when_date_and_description_match_but_amount_differs() -> (
    None
):
    row = _row(when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Coffee Shop")
    split = _split(guid="s1", amount=Decimal("-12.34"))
    existing = (
        _transaction(guid="t1", when=date(2026, 1, 11), description="Coffee Shop", splits=(split,)),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.AMOUNT_MISMATCH
    assert result.matched_splits == (split,)
    assert result.matched_transaction_guid == "t1"


def test_a_split_with_online_id_is_never_an_amount_mismatch_candidate() -> None:
    """FR-006: a split already carrying an online_id must never be an AMOUNT_MISMATCH candidate."""
    row = _row(
        when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Coffee Shop", bank_id=None
    )
    split = _split(guid="s1", amount=Decimal("-12.34"), online_id="txn-other")
    existing = (
        _transaction(guid="t1", when=date(2026, 1, 11), description="Coffee Shop", splits=(split,)),
    )

    (result,) = detect_duplicates((row,), existing)

    assert result.classification is DuplicateClassification.NEW
    assert result.matched_splits == ()


def test_amount_mismatch_consumes_the_split_so_a_second_row_cannot_also_claim_it() -> None:
    row_a = _row(when=date(2026, 1, 10), amount=Decimal("-20.00"), narrative="Coffee Shop")
    row_b = _row(when=date(2026, 1, 10), amount=Decimal("-30.00"), narrative="Coffee Shop")
    split = _split(guid="s1", amount=Decimal("-12.34"))
    existing = (
        _transaction(guid="t1", when=date(2026, 1, 11), description="Coffee Shop", splits=(split,)),
    )

    result_a, result_b = detect_duplicates((row_a, row_b), existing)

    assert result_a.classification is DuplicateClassification.AMOUNT_MISMATCH
    assert result_a.matched_splits == (split,)
    assert result_b.classification is DuplicateClassification.NEW
    assert result_b.matched_splits == ()
