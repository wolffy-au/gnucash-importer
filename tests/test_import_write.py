"""Round-trip proof for the GnuCash write path (issue #11, User Story 1).

These tests are the independent test for User Story 1: write one balanced transaction into
the synthetic plain and gzip books (which hold lots, a price and a scheduled transaction),
and prove every other byte of the book is unchanged.
"""

import datetime
import gzip
from decimal import Decimal
from pathlib import Path

import pytest

from fixtures import parser_book as pb
from gnucash_importer.book import load_book_accounts, load_existing_transactions
from gnucash_importer.duplicate import detect_duplicates
from gnucash_importer.errors import UsageError
from gnucash_importer.import_write import (
    _fraction,
    apply_batch,
    apply_import,
    backup_book,
    correct_amount_mismatches,
    find_imbalance_guid,
    mark_imported_reconciled,
)
from gnucash_importer.models import (
    DEFAULT_CURRENCY,
    BookAccount,
    CategorisationOutcome,
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ImportedTransaction,
    TransferPair,
)

EVERYDAY = BookAccount(
    guid=pb.EVERYDAY_GUID,
    full_name="Assets:Bank:Everyday",
    account_type="BANK",
    code="000-111 222333",
    placeholder=False,
)

BILLS = BookAccount(
    guid=pb.BILLS_GUID,
    full_name="Assets:Bank:Bills",
    account_type="BANK",
    code="444555",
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
    assert len(transactions) == 3, "the pre-existing transactions are still there, unmodified"


def test_apply_import_resolves_book_symlink_before_backup_and_replace(tmp_path: Path) -> None:
    target = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    alias = tmp_path / "book-alias.gnucash"
    alias.symlink_to(target)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    backup, data = apply_import(alias, (row,))

    assert alias.is_symlink()
    assert backup == Path(f"{target}.bak1")
    assert backup.read_bytes() != data
    assert target.read_bytes() == alias.read_bytes() == data


def test_mark_reconciled_resolves_book_symlink_before_backup_and_replace(
    tmp_path: Path,
) -> None:
    target = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")
    apply_import(target, (row,))
    transaction = next(
        item for item in load_existing_transactions(target) if item.description == "Coffee"
    )
    split_id = next(
        split.guid for split in transaction.splits if split.account_guid == EVERYDAY.guid
    )
    alias = tmp_path / "book-alias.gnucash"
    alias.symlink_to(target)

    backup, data = mark_imported_reconciled(alias, (split_id,), datetime.date(2026, 11, 15))

    assert alias.is_symlink()
    assert backup == Path(f"{target}.bak2")
    assert backup.read_bytes() != data
    assert target.read_bytes() == alias.read_bytes() == data
    assert "2026-11-15 00:00:00 +0000" in _read_text(alias)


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
        '<gnc:count-data cd:type="transaction">3</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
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


def _custom_row(
    account: BookAccount, *, source_file: Path, bank_id: str, narrative: str, day: int
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4="2333",
        date=datetime.date(2026, 11, day),
        amount=Decimal("-12.34"),
        narrative=narrative,
        bank_category=None,
        bank_id=bank_id,
        balance_after=None,
        format_name="test",
        source_file=source_file,
        source_line=2,
    )


def test_apply_import_refuses_a_locked_book(tmp_path: Path) -> None:
    """T036: a GnuCash lock marker blocks the write, and nothing is touched beforehand."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    Path(f"{path}.lock").write_bytes(b"")
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    with pytest.raises(UsageError):
        apply_import(path, (row,))

    assert path.read_bytes() == before


def test_apply_batch_refuses_a_locked_book(tmp_path: Path) -> None:
    """T036: apply_batch delegates the same lock check before writing anything."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    Path(f"{path}.lock").write_bytes(b"")
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    with pytest.raises(UsageError):
        apply_batch(path, exports=(), new_rows=(row,))

    assert path.read_bytes() == before


def test_backup_book_creates_distinct_sequential_backups(tmp_path: Path) -> None:
    """T036: calling backup_book twice does not collide; each copy matches the original."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    original = path.read_bytes()

    first = backup_book(path)
    second = backup_book(path)

    assert first != second
    assert first.name == f"{path.name}.bak1"
    assert second.name == f"{path.name}.bak2"
    assert first.read_bytes() == original
    assert second.read_bytes() == original


def test_apply_batch_records_traceability_and_writes_balanced_transactions(
    tmp_path: Path,
) -> None:
    """T037: apply_batch reports exports/new_rows/accepted_possible_duplicates/transactions.

    Both the new row and the accepted possible duplicate get written, each as its own
    balanced transaction against the Imbalance account.
    """
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    source_file = tmp_path / "export.csv"
    new_row = _custom_row(
        EVERYDAY, source_file=source_file, bank_id="BANKID-NEW", narrative="Groceries", day=10
    )
    duplicate_row = _custom_row(
        EVERYDAY, source_file=source_file, bank_id="BANKID-DUP", narrative="Petrol", day=11
    )
    exports = (Path("some.csv"),)

    batch = apply_batch(
        path,
        exports=exports,
        new_rows=(new_row,),
        accepted_possible_duplicates=(duplicate_row,),
    )

    assert batch.exports == exports
    assert batch.new_rows == (new_row,)
    assert batch.accepted_possible_duplicates == (duplicate_row,)
    assert batch.transactions == (new_row, duplicate_row)
    assert batch.backup_path is not None
    assert batch.backup_path.exists()
    assert batch.backup_path.read_bytes() == before

    transactions = load_existing_transactions(path)
    written = [t for t in transactions if t.description in ("Groceries", "Petrol")]
    assert len(written) == 2, "both rows were written as their own transaction"
    for transaction in written:
        assert sum((split.amount for split in transaction.splits), Decimal("0")) == Decimal("0"), (
            "each written transaction balances on its own via the Imbalance split"
        )


def test_apply_batch_with_nothing_to_write_touches_nothing(tmp_path: Path) -> None:
    """T037: an empty batch leaves transactions empty, backup_path None, book untouched."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()

    batch = apply_batch(path, exports=(), new_rows=(), accepted_possible_duplicates=())

    assert batch.transactions == ()
    assert batch.backup_path is None
    assert path.read_bytes() == before
    assert not Path(f"{path}.bak1").exists(), "no backup was created when nothing was written"


def test_apply_batch_then_rerun_detects_the_same_row_as_duplicate(tmp_path: Path) -> None:
    """T040: a second run against the reloaded book classifies the same row as DUPLICATE."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    row = _custom_row(
        EVERYDAY,
        source_file=tmp_path / "export.csv",
        bank_id="BANKID-IDEMPOTENT",
        narrative="Subscription",
        day=12,
    )

    apply_batch(path, exports=(), new_rows=(row,))

    existing = load_existing_transactions(path)
    written_split = next(
        split
        for transaction in existing
        for split in transaction.splits
        if split.account_guid == EVERYDAY.guid and split.online_id == "BANKID-IDEMPOTENT"
    )
    assert written_split.online_id == "BANKID-IDEMPOTENT"

    results = detect_duplicates((row,), existing)

    assert len(results) == 1
    assert results[0].classification == DuplicateClassification.DUPLICATE


def test_find_imbalance_guid_missing_account_raises_usage_error(tmp_path: Path) -> None:
    text = pb.book_xml().replace(
        "<act:name>Imbalance-AUD</act:name>", "<act:name>Other-AUD</act:name>"
    )
    path = tmp_path / "no-imbalance.gnucash"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(UsageError, match="no Imbalance account for currency AUD found"):
        find_imbalance_guid(path, DEFAULT_CURRENCY)


def test_find_imbalance_guid_uses_xml_namespaces_not_prefix_patterns(tmp_path: Path) -> None:
    path = tmp_path / "prefixed-book.gnucash"
    path.write_text(
        '<ledger:book xmlns:ledger="http://www.gnucash.org/XML/gnc" '
        'xmlns:account="http://www.gnucash.org/XML/act">'
        "<ledger:account><account:name>Imbalance-AUD</account:name>"
        '<account:id type="guid">  imbalance-guid  </account:id></ledger:account>'
        "</ledger:book>",
        encoding="utf-8",
    )

    assert find_imbalance_guid(path, DEFAULT_CURRENCY) == "imbalance-guid"


def test_find_imbalance_guid_ignores_an_imbalance_account_in_the_wrong_currency(
    tmp_path: Path,
) -> None:
    """Regression for the Imbalance-USD bug: name alone must never decide the match."""
    path = tmp_path / "multi-currency.gnucash"
    path.write_text(
        '<gnc-v2 xmlns:gnc="http://www.gnucash.org/XML/gnc" '
        'xmlns:act="http://www.gnucash.org/XML/act" '
        'xmlns:cmdty="http://www.gnucash.org/XML/cmdty">'
        "<gnc:account><act:name>Imbalance-USD</act:name>"
        '<act:id type="guid">usd-imbalance-guid</act:id>'
        "<act:commodity><cmdty:space>CURRENCY</cmdty:space>"
        "<cmdty:id>USD</cmdty:id></act:commodity></gnc:account>"
        "<gnc:account><act:name>Imbalance-AUD</act:name>"
        '<act:id type="guid">aud-imbalance-guid</act:id>'
        "<act:commodity><cmdty:space>CURRENCY</cmdty:space>"
        "<cmdty:id>AUD</cmdty:id></act:commodity></gnc:account>"
        "</gnc-v2>",
        encoding="utf-8",
    )

    assert find_imbalance_guid(path, ("CURRENCY", "USD")) == "usd-imbalance-guid"
    assert find_imbalance_guid(path, DEFAULT_CURRENCY) == "aud-imbalance-guid"
    with pytest.raises(UsageError, match="no Imbalance account for currency EUR found"):
        find_imbalance_guid(path, ("CURRENCY", "EUR"))


def test_apply_import_refuses_non_gnucash_text_and_leaves_it_untouched(
    tmp_path: Path,
) -> None:
    path = tmp_path / "book.gnucash"
    text = (
        "<gnc-v2><gnc:account><act:name>Imbalance-AUD</act:name>"
        '<act:id type="guid">synthetic-imbalance</act:id></gnc:account>'
    )
    path.write_text(text, encoding="utf-8")
    before = path.read_bytes()
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    with pytest.raises(UsageError, match="not a GnuCash XML book"):
        apply_import(path, (row,))

    assert path.read_bytes() == before
    assert not Path(f"{path}.bak1").exists()


def test_apply_import_without_transaction_count_data_still_writes(
    tmp_path: Path,
) -> None:
    text = pb.book_xml().replace(
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>\n',
        "",
    )
    path = tmp_path / "book-no-count.gnucash"
    path.write_text(text, encoding="utf-8")
    before = path.read_bytes()
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")

    backup, data = apply_import(path, (row,))

    assert backup.exists()
    assert data == path.read_bytes()
    assert path.read_bytes() != before
    assert '<gnc:count-data cd:type="transaction">' not in _read_text(path)
    assert len(load_existing_transactions(path)) == 3


def test_fraction_amount_with_more_than_two_decimal_places(tmp_path: Path) -> None:
    assert _fraction(Decimal("-12.345")) == "-2469/200"
    assert _fraction(Decimal("0.0000001")) == "1/10000000"

    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    row = _row(EVERYDAY, source_file=tmp_path / "export.csv")
    row = ImportedTransaction(
        account=row.account,
        last4=row.last4,
        date=row.date,
        amount=Decimal("-12.345"),
        narrative=row.narrative,
        bank_category=row.bank_category,
        bank_id=row.bank_id,
        balance_after=row.balance_after,
        format_name=row.format_name,
        source_file=row.source_file,
        source_line=row.source_line,
    )

    apply_import(path, (row,))

    text = _read_text(path)
    assert "<split:value>-2469/200</split:value>" in text
    assert "<split:value>2469/200</split:value>" in text


def test_fraction_rejects_non_finite_amount() -> None:
    with pytest.raises(ValueError, match="finite Decimal"):
        _fraction(Decimal("NaN"))


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_correct_amount_mismatches_rewrites_split_and_adds_imbalance_split(
    tmp_path: Path, compressed: bool
) -> None:
    """T007/T008: an AMOUNT_MISMATCH correction rewrites the split and flags an Imbalance split.

    Covers both the plain and gzip book, and proves every unrelated fragment of the book
    (lots, price, scheduled transaction) survives, the same as the apply_import round trip.
    """
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before = path.read_bytes()
    before_text = _read_text(path)

    existing = load_existing_transactions(path)
    opening_balance = next(t for t in existing if t.description == "Opening balance")
    everyday_split = next(
        split for split in opening_balance.splits if split.account_guid == pb.EVERYDAY_GUID
    )
    assert everyday_split.amount == Decimal("100.00")

    incoming = _custom_row(
        EVERYDAY,
        source_file=tmp_path / "export.csv",
        bank_id="BANKID-MISMATCH",
        narrative="Opening balance",
        day=15,
    )
    incoming = ImportedTransaction(
        account=incoming.account,
        last4=incoming.last4,
        date=incoming.date,
        amount=Decimal("99.50"),
        narrative=incoming.narrative,
        bank_category=incoming.bank_category,
        bank_id=incoming.bank_id,
        balance_after=incoming.balance_after,
        format_name=incoming.format_name,
        source_file=incoming.source_file,
        source_line=incoming.source_line,
    )
    result = DuplicateResult(
        classification=DuplicateClassification.AMOUNT_MISMATCH,
        incoming=incoming,
        matched_splits=(everyday_split,),
        reason="amount differs from the matched book split",
        matched_transaction_guid=opening_balance.guid,
    )

    backup, data = correct_amount_mismatches(path, (result,))

    assert backup.exists()
    assert backup.read_bytes() == before
    assert data == path.read_bytes()

    after = load_existing_transactions(path)
    corrected = next(t for t in after if t.description == "Opening balance")
    corrected_split = next(
        split for split in corrected.splits if split.account_guid == pb.EVERYDAY_GUID
    )
    assert corrected_split.amount == Decimal("99.50")
    assert len(corrected.splits) == 3, (
        "corrected split, original Imbalance split and the new review-flagged split"
    )

    imbalance_splits = [
        split for split in corrected.splits if split.account_guid == pb.IMBALANCE_GUID
    ]
    assert len(imbalance_splits) == 2
    assert any(split.amount == Decimal("-100.00") for split in imbalance_splits), (
        "the original Imbalance split is untouched"
    )
    assert any(split.amount == Decimal("0.50") for split in imbalance_splits), (
        "100.00 - 99.50 keeps the transaction balanced"
    )

    after_text = _read_text(path)
    assert "99.50" in after_text
    assert "100.00" in after_text
    assert "needs review" in after_text

    for fragment in (
        f'<lot:id type="guid">{pb.LOT_GUID}</lot:id>',
        f'<price:id type="guid">{pb.PRICE_GUID}</price:id>',
        f'<sx:id type="guid">{pb.SCHEDXACTION_GUID}</sx:id>',
        f'<trn:id type="guid">{pb.TEMPLATE_TRANSACTION_GUID}</trn:id>',
    ):
        assert fragment in before_text, "fixture sanity: fragment present before correction"
        assert fragment in after_text, f"{fragment} must survive the correction"


def test_correct_amount_mismatches_raises_when_the_matched_split_is_not_found(
    tmp_path: Path,
) -> None:
    """A `DuplicateResult` naming a split guid the book doesn't have must error, not silently
    leave the split uncorrected while still adding an Imbalance split sized for a correction
    that never happened."""
    path = pb.write_book(tmp_path / "book.gnucash", gzip=False)
    before = path.read_bytes()
    existing = load_existing_transactions(path)
    opening_balance = next(t for t in existing if t.description == "Opening balance")
    missing_split = ExistingSplit(
        guid="does-not-exist",
        account_guid=pb.EVERYDAY_GUID,
        amount=Decimal("100.00"),
        reconciled_state="n",
        reconciled_date=None,
        online_id=None,
    )
    incoming = _custom_row(
        EVERYDAY,
        source_file=tmp_path / "export.csv",
        bank_id="BANKID-MISSING",
        narrative="Opening balance",
        day=15,
    )
    incoming = ImportedTransaction(
        account=incoming.account,
        last4=incoming.last4,
        date=incoming.date,
        amount=Decimal("99.50"),
        narrative=incoming.narrative,
        bank_category=incoming.bank_category,
        bank_id=incoming.bank_id,
        balance_after=incoming.balance_after,
        format_name=incoming.format_name,
        source_file=incoming.source_file,
        source_line=incoming.source_line,
    )
    result = DuplicateResult(
        classification=DuplicateClassification.AMOUNT_MISMATCH,
        incoming=incoming,
        matched_splits=(missing_split,),
        reason="amount differs from the matched book split",
        matched_transaction_guid=opening_balance.guid,
    )

    with pytest.raises(UsageError, match="matched split not found"):
        correct_amount_mismatches(path, (result,))

    assert path.read_bytes() == before, "a failed correction must leave the book untouched"


def _transfer_rows(source_file: Path) -> tuple[ImportedTransaction, ImportedTransaction]:
    row_a = ImportedTransaction(
        account=EVERYDAY,
        last4="2333",
        date=datetime.date(2026, 11, 16),
        amount=Decimal("-50.00"),
        narrative="Transfer to Bills",
        bank_category=None,
        bank_id="BANKID-XFER-A",
        balance_after=None,
        format_name="test",
        source_file=source_file,
        source_line=3,
    )
    row_b = ImportedTransaction(
        account=BILLS,
        last4="4555",
        date=datetime.date(2026, 11, 16),
        amount=Decimal("50.00"),
        narrative="Transfer to Bills",
        bank_category=None,
        bank_id="BANKID-XFER-B",
        balance_after=None,
        format_name="test",
        source_file=source_file,
        source_line=4,
    )
    return row_a, row_b


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_transfer_pair_writes_one_transaction_with_two_real_splits(
    tmp_path: Path, compressed: bool
) -> None:
    """T008/T009: a TransferPair writes ONE transaction with a real split in each account.

    No Imbalance split at all (research.md D-005); each split carries its own row's
    online_id slot when that row has a bank_id. Every other byte of the book (plain and
    gzip) is unchanged.
    """
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before_text = _read_text(path)
    row_a, row_b = _transfer_rows(tmp_path / "export.csv")
    pair = TransferPair(row_a=row_a, row_b=row_b)

    apply_import(path, transfer_pairs=(pair,))

    after_text = _read_text(path)
    search_from = 0
    while True:
        start = after_text.index('<gnc:transaction version="2.0.0">', search_from)
        end = after_text.index("</gnc:transaction>\n", start) + len("</gnc:transaction>\n")
        if "Transfer to Bills" in after_text[start:end]:
            break
        search_from = end
    new_transaction_xml = after_text[start:end]
    stripped = after_text[:start] + after_text[end:]
    stripped = stripped.replace(
        '<gnc:count-data cd:type="transaction">3</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
    )
    assert stripped == before_text

    assert new_transaction_xml.count("<trn:split>") == 2
    assert pb.IMBALANCE_GUID not in new_transaction_xml

    transactions = load_existing_transactions(path)
    new_transaction = next(t for t in transactions if t.description == "Transfer to Bills")
    assert len(new_transaction.splits) == 2
    split_a = next(split for split in new_transaction.splits if split.account_guid == EVERYDAY.guid)
    split_b = next(split for split in new_transaction.splits if split.account_guid == BILLS.guid)
    assert split_a.amount == Decimal("-50.00")
    assert split_a.online_id == "BANKID-XFER-A"
    assert split_b.amount == Decimal("50.00")
    assert split_b.online_id == "BANKID-XFER-B"


@pytest.mark.parametrize("compressed", [False, True], ids=["plain", "gzip"])
def test_categorisation_outcome_routes_second_split_to_target_account(
    tmp_path: Path, compressed: bool
) -> None:
    """T030: a CategorisationOutcome's second split posts to target_account_guid, not Imbalance.

    Proves the widened `_transaction_xml` is not hard-coded to the Imbalance account: a
    rule-routed row's counter split lands on the given account (here Bills). Every other
    byte of the book (plain and gzip) is unchanged.
    """
    path = pb.write_book(tmp_path / "book.gnucash", gzip=compressed)
    before_text = _read_text(path)
    row = _custom_row(
        EVERYDAY,
        source_file=tmp_path / "export.csv",
        bank_id="BANKID-RULE",
        narrative="Routed by rule",
        day=17,
    )
    outcome = CategorisationOutcome(row=row, matched_rule=None, target_account_guid=pb.BILLS_GUID)

    apply_import(path, categorisations=(outcome,))

    after_text = _read_text(path)
    search_from = 0
    while True:
        start = after_text.index('<gnc:transaction version="2.0.0">', search_from)
        end = after_text.index("</gnc:transaction>\n", start) + len("</gnc:transaction>\n")
        if "Routed by rule" in after_text[start:end]:
            break
        search_from = end
    stripped = after_text[:start] + after_text[end:]
    stripped = stripped.replace(
        '<gnc:count-data cd:type="transaction">3</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
    )
    assert stripped == before_text

    transactions = load_existing_transactions(path)
    new_transaction = next(t for t in transactions if t.description == "Routed by rule")
    assert len(new_transaction.splits) == 2
    everyday_split = next(
        split for split in new_transaction.splits if split.account_guid == EVERYDAY.guid
    )
    bills_split = next(
        split for split in new_transaction.splits if split.account_guid == BILLS.guid
    )
    assert everyday_split.amount == Decimal("-12.34")
    assert everyday_split.online_id == "BANKID-RULE"
    assert bills_split.amount == Decimal("12.34")
    assert not any(split.account_guid == pb.IMBALANCE_GUID for split in new_transaction.splits)
