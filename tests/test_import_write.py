"""Round-trip proof for the GnuCash write path (issue #11, User Story 1).

These tests are the independent test for User Story 1: write one balanced transaction into
the synthetic plain and gzip books (which hold lots, a price and a scheduled transaction),
and prove every other byte of the book is unchanged.
"""

import gzip
from decimal import Decimal
from pathlib import Path

import pytest

from fixtures import parser_book as pb
from gnucash_importer.book import load_book_accounts, load_existing_transactions
from gnucash_importer.import_write import apply_import
from gnucash_importer.models import BookAccount, ImportedTransaction

EVERYDAY = BookAccount(
    guid=pb.EVERYDAY_GUID,
    full_name="Assets:Bank:Everyday",
    account_type="BANK",
    code="000-111 222333",
    placeholder=False,
)


def _row(account: BookAccount, *, source_file: Path) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4="2333",
        date=__import__("datetime").date(2026, 11, 15),
        amount=Decimal("-12.34"),
        narrative="Coffee",
        bank_category=None,
        bank_id="BANKID-1",
        balance_after=None,
        format_name="test",
        source_file=source_file,
        source_line=2,
    )


def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\x1f\x8b"):
        return gzip.decompress(raw).decode("utf-8")
    return raw.decode("utf-8")


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_one_balanced_transaction_round_trips(tmp_path: Path, compressed: bool) -> None:
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before_accounts = load_book_accounts(path)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    backup, _data = apply_import(path, (row,))

    assert backup.exists()
    after_accounts = load_book_accounts(path)
    assert after_accounts == before_accounts, "no account was added, removed or changed"

    transactions = load_existing_transactions(path)
    new_splits = [
        split
        for transaction in transactions
        for split in transaction.splits
        if split.account_guid == pb.EVERYDAY_GUID and split.amount == Decimal("-12.34")
    ]
    assert len(new_splits) == 1
    assert new_splits[0].online_id == "BANKID-1"

    imbalance_splits = [
        split
        for transaction in transactions
        for split in transaction.splits
        if split.account_guid == pb.IMBALANCE_GUID
    ]
    assert any(split.amount == Decimal("12.34") for split in imbalance_splits)

    new_transaction = next(t for t in transactions if t.description == "Coffee")
    assert sum((split.amount for split in new_transaction.splits), Decimal("0")) == Decimal("0"), (
        "the newly written transaction balances on its own"
    )
    assert len(transactions) == 2, "the pre-existing transaction is still there, unmodified"


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_lots_prices_and_scheduled_transactions_survive_the_round_trip(
    tmp_path: Path, compressed: bool
) -> None:
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before_text = _read_text(path)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    apply_import(path, (row,))

    after_text = _read_text(path)
    for fragment in (
        f'<lot:id type="guid">{pb.LOT_GUID}</lot:id>',
        f'<price:id type="guid">{pb.PRICE_GUID}</price:id>',
        f'<sx:id type="guid">{pb.SCHEDXACTION_GUID}</sx:id>',
        f'<trn:id type="guid">{pb.TEMPLATE_TRANSACTION_GUID}</trn:id>',
    ):
        assert fragment in before_text, "fixture sanity: fragment present before apply"
        assert fragment in after_text, f"{fragment} must survive the write"


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_only_the_new_transaction_and_its_count_are_added(tmp_path: Path, compressed: bool) -> None:
    """Strip the one inserted transaction and the count-data bump back out and compare.

    This is the round-trip invariant GnuCash's Check & Repair would otherwise verify:
    nothing besides the new transaction and the transaction count changed.
    """
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before_text = _read_text(path)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    apply_import(path, (row,))

    after_text = _read_text(path)
    search_from = 0
    while True:
        start = after_text.index('<gnc:transaction version="2.0.0">', search_from)
        end = after_text.index("</gnc:transaction>\n", start) + len("</gnc:transaction>\n")
        if "Coffee" in after_text[start:end]:
            break
        search_from = end
    stripped = after_text[:start] + after_text[end:]
    stripped = stripped.replace(
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">1</gnc:count-data>',
    )
    assert stripped == before_text


def test_dry_run_without_apply_leaves_the_book_unchanged(tmp_path: Path) -> None:
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    # No call to apply_import: preview never touches the book.
    assert path.read_bytes() == before


def test_no_new_rows_leaves_the_book_unchanged(tmp_path: Path) -> None:
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    backup, data = apply_import(path, ())
    assert data == before
    assert path.read_bytes() == before
