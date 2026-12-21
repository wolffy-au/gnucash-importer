from datetime import date
from decimal import Decimal
from pathlib import Path

from gnucash_importer.models import BookAccount, ImportedTransaction
from gnucash_importer.transfer import find_transfer_pairs

_EVERYDAY = BookAccount(
    guid="g-everyday",
    full_name="Assets:Bank:Everyday",
    account_type="BANK",
    code="000-111",
    placeholder=False,
)
_BILLS = BookAccount(
    guid="g-bills",
    full_name="Assets:Bank:Bills",
    account_type="BANK",
    code="000-222",
    placeholder=False,
)
_SAVINGS = BookAccount(
    guid="g-savings",
    full_name="Assets:Bank:Savings",
    account_type="BANK",
    code="000-333",
    placeholder=False,
)
_US_SAVINGS = BookAccount(
    guid="g-us-savings",
    full_name="Assets:Bank:US Savings",
    account_type="BANK",
    code="000-444",
    placeholder=False,
    commodity=("CURRENCY", "USD"),
)


def _row(
    account: BookAccount,
    amount: Decimal,
    day: date,
    *,
    line: int = 1,
    narrative: str = "Transfer",
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4="2333",
        date=day,
        amount=amount,
        narrative=narrative,
        bank_category=None,
        bank_id=None,
        balance_after=None,
        format_name="debit-credit-balance",
        source_file=Path("nov.csv"),
        source_line=line,
    )


def test_opposite_equal_amounts_within_window_pair_with_negative_as_row_a() -> None:
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    money_in = _row(_BILLS, Decimal("50.00"), date(2026, 11, 8), line=2)

    result = find_transfer_pairs([money_in, money_out])

    assert result.ambiguous == ()
    assert len(result.pairs) == 1
    pair = result.pairs[0]
    assert pair.row_a == money_out
    assert pair.row_b == money_in


def test_dates_four_days_apart_never_pair_and_are_not_ambiguous() -> None:
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 1), line=1)
    money_in = _row(_BILLS, Decimal("50.00"), date(2026, 11, 5), line=2)

    result = find_transfer_pairs([money_out, money_in])

    assert result.pairs == ()
    assert result.ambiguous == ()


def test_amounts_off_by_one_cent_never_pair_no_tolerance() -> None:
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    money_in = _row(_BILLS, Decimal("50.01"), date(2026, 11, 5), line=2)

    result = find_transfer_pairs([money_out, money_in])

    assert result.pairs == ()
    assert result.ambiguous == ()


def test_same_account_rows_never_pair() -> None:
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    money_in = _row(_EVERYDAY, Decimal("50.00"), date(2026, 11, 5), line=2)

    result = find_transfer_pairs([money_out, money_in])

    assert result.pairs == ()
    assert result.ambiguous == ()


def test_opposite_amounts_in_different_currencies_never_pair() -> None:
    """A numeric coincidence across currencies is never a real transfer (same amount, not value)."""
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    money_in = _row(_US_SAVINGS, Decimal("50.00"), date(2026, 11, 5), line=2)

    result = find_transfer_pairs([money_out, money_in])

    assert result.pairs == ()
    assert result.ambiguous == ()


def test_one_negative_row_with_two_positive_candidates_is_ambiguous() -> None:
    money_out = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    candidate_a = _row(_BILLS, Decimal("50.00"), date(2026, 11, 6), line=2)
    candidate_b = _row(_SAVINGS, Decimal("50.00"), date(2026, 11, 7), line=3)

    result = find_transfer_pairs([money_out, candidate_a, candidate_b])

    assert result.pairs == ()
    assert set(result.ambiguous) == {money_out, candidate_a, candidate_b}
    assert len(result.ambiguous) == 3


def test_complete_bipartite_group_pairs_off_two_separate_transfers() -> None:
    out_1 = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    out_2 = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=2)
    in_1 = _row(_BILLS, Decimal("50.00"), date(2026, 11, 5), line=3)
    in_2 = _row(_BILLS, Decimal("50.00"), date(2026, 11, 5), line=4)

    result = find_transfer_pairs([out_1, out_2, in_1, in_2])

    assert len(result.pairs) == 2
    assert result.ambiguous == ()

    paired_rows = {row for pair in result.pairs for row in (pair.row_a, pair.row_b)}
    assert paired_rows == {out_1, out_2, in_1, in_2}
    for pair in result.pairs:
        assert pair.row_a.amount < 0
        assert pair.row_b.amount > 0


def test_row_with_no_opposite_candidate_is_neither_paired_nor_ambiguous() -> None:
    lone_negative = _row(_EVERYDAY, Decimal("-50.00"), date(2026, 11, 5), line=1)
    another_negative = _row(_BILLS, Decimal("-50.00"), date(2026, 11, 5), line=2)

    result = find_transfer_pairs([lone_negative, another_negative])

    assert result.pairs == ()
    assert result.ambiguous == ()
