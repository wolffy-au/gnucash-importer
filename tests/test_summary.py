import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gnucash_importer.book import BookAccounts, load_book_accounts
from gnucash_importer.mapping import AccountMapping, resolve_account
from gnucash_importer.models import ImportedTransaction
from gnucash_importer.parsers.csv_export import ExportRow, read_export
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry
from gnucash_importer.summary import RunResult, summarise


@pytest.fixture
def fmt() -> ExportFormat:
    (default,) = FormatRegistry.load(None).formats
    return default


@pytest.fixture
def accounts(book_path: Path) -> BookAccounts:
    return load_book_accounts(book_path)


def _mappings(
    rows: tuple[ExportRow, ...], accounts: BookAccounts
) -> dict[str | None, AccountMapping]:
    values = {row.account_value for row in rows}
    return {value: resolve_account(value or "", accounts) for value in values}


def _run(fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts) -> RunResult:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    return summarise(rows, _mappings(rows, accounts), fmt)


def test_one_summary_per_account_sorted_by_name(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    result = _run(fixtures_dir, fmt, accounts)
    assert result.format_name == "debit-credit-balance"
    assert [s.account.full_name for s in result.summaries] == [
        "Assets:Bank:Bills",
        "Assets:Bank:Everyday",
        "Liabilities:Home Loan",
    ]
    assert result.skipped == ()


def test_summary_counts_dates_and_balances(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    by_name = {s.account.full_name: s for s in _run(fixtures_dir, fmt, accounts).summaries}
    everyday = by_name["Assets:Bank:Everyday"]
    assert everyday.last4 == "2333"
    assert everyday.count == 5
    assert (everyday.earliest, everyday.latest) == (date(2026, 11, 5), date(2026, 12, 17))
    assert everyday.opening_balance == Decimal("1000.00")
    assert everyday.closing_balance == Decimal("1871.50")
    loan = by_name["Liabilities:Home Loan"]
    assert loan.opening_balance == Decimal("-250000.00")
    assert loan.closing_balance == Decimal("-250512.34")


def test_opening_plus_amounts_equals_closing_exactly(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    result = _run(fixtures_dir, fmt, accounts)
    for summary in result.summaries:
        amounts = [r.amount for r in result.records if r.account == summary.account]
        assert summary.opening_balance is not None
        assert summary.opening_balance + sum(amounts) == summary.closing_balance


def test_identical_rows_stay_separate_records(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    records = _run(fixtures_dir, fmt, accounts).records
    coffee = [r for r in records if r.narrative == "COFFEE SHOP"]
    assert len(coffee) == 2
    assert {r.source_line for r in coffee} == {6, 7}


def test_records_keep_the_file_order_and_every_field(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    records = _run(fixtures_dir, fmt, accounts).records
    assert [r.source_line for r in records] == list(range(2, 11))
    first = records[2]
    assert isinstance(first, ImportedTransaction)
    assert {f.name for f in dataclasses.fields(first)} == {
        "account",
        "last4",
        "date",
        "amount",
        "narrative",
        "bank_category",
        "bank_id",
        "balance_after",
        "format_name",
        "source_file",
        "source_line",
    }
    assert first.account.full_name == "Assets:Bank:Bills"
    assert first.last4 == "4555"
    assert first.date == date(2026, 11, 15)
    assert first.amount == Decimal("-80.25")
    assert first.narrative == "POWER CO   "
    assert first.bank_category == "PAYMENT"
    assert first.bank_id == "000123"
    assert first.balance_after == Decimal("69.75")
    assert first.format_name == "debit-credit-balance"
    assert first.source_file == fixtures_dir / "parser-all-accounts.csv"
    assert first.source_line == 4


def test_records_and_skipped_rows_add_up_to_rows_read(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    result = _run(fixtures_dir, fmt, accounts)
    skipped_rows = sum(s.row_count for s in result.skipped)
    assert len(result.records) + skipped_rows == 9


def test_an_oldest_first_format_checks_the_chain_the_other_way(
    tmp_path: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    from gnucash_importer.parsers.formats import RowOrder

    oldest_first = dataclasses.replace(fmt, row_order=RowOrder.OLDEST_FIRST)
    path = tmp_path / "oldest.csv"
    path.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        "000111222333,01/11/2026,A,,10.00,110.00,,\n"
        "000111222333,02/11/2026,B,5.00,,105.00,,\n",
        encoding="utf-8",
    )
    rows = read_export(path, oldest_first).rows
    (summary,) = summarise(rows, _mappings(rows, accounts), oldest_first).summaries
    assert summary.opening_balance == Decimal("100.00")
    assert summary.closing_balance == Decimal("105.00")
