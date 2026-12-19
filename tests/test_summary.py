import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gnucash_importer.book import BookAccounts, load_book_accounts
from gnucash_importer.errors import DataError, Problem
from gnucash_importer.mapping import AccountMapping, resolve_account
from gnucash_importer.models import ImportedTransaction
from gnucash_importer.parsers.csv_export import ExportRow, read_export
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry
from gnucash_importer.summary import RunResult, SkippedAccount, summarise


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


# --- User story 2: problems and skipped accounts ------------------------------------------


def _summarise_fixture(
    fixtures_dir: Path, name: str, fmt: ExportFormat, accounts: BookAccounts
) -> RunResult:
    rows = read_export(fixtures_dir / name, fmt).rows
    return summarise(rows, _mappings(rows, accounts), fmt)


def test_a_balance_break_names_the_account_and_both_lines(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    with pytest.raises(DataError) as caught:
        _summarise_fixture(fixtures_dir, "parser-defect-balance-break.csv", fmt, accounts)
    (problem,) = caught.value.problems
    assert (problem.line, problem.end_line, problem.field) == (2, 3, "account …2333")
    assert problem.message == "balance does not follow: 950.00 + -20.00 = 930.00, file says 940.00"
    assert problem.file == fixtures_dir / "parser-defect-balance-break.csv"


def test_unmapped_accounts_are_skipped_not_recorded(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    result = _summarise_fixture(fixtures_dir, "parser-unmapped.csv", fmt, accounts)
    assert result.skipped == (SkippedAccount(last4="0888", row_count=2),)
    assert {r.last4 for r in result.records} == {"2333"}
    assert len(result.records) + 2 == 4


def test_every_account_unmapped_gives_no_records_and_succeeds(
    tmp_path: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    path = tmp_path / "unmapped-only.csv"
    path.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        "000222000888,01/11/2026,A,1.00,,1.00,,\n",
        encoding="utf-8",
    )
    rows = read_export(path, fmt).rows
    result = summarise(rows, _mappings(rows, accounts), fmt)
    assert result.records == ()
    assert result.summaries == ()
    assert result.skipped == (SkippedAccount(last4="0888", row_count=1),)


@pytest.mark.parametrize(
    ("fixture", "expected"),
    [
        (
            "parser-defect-ambiguous.csv",
            "account …7777: matches more than one account code: Assets:Bank:Old Savings, "
            "Assets:Bank:Spare; give it a CSV import account map entry in GnuCash or fix the "
            "codes",
        ),
        (
            "parser-defect-placeholder.csv",
            "account …6777: maps to Assets:Bank, a placeholder account that cannot hold "
            "transactions; map it to another account in GnuCash",
        ),
        (
            "parser-defect-stale-map.csv",
            "account …0666: GnuCash's CSV import account map points to an account that is no "
            "longer in the book; fix or remove the entry in GnuCash",
        ),
    ],
)
def test_mapping_problems_name_the_file_and_account(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts, fixture: str, expected: str
) -> None:
    with pytest.raises(DataError) as caught:
        _summarise_fixture(fixtures_dir, fixture, fmt, accounts)
    (problem,) = caught.value.problems
    assert problem.render() == f"{fixtures_dir / fixture}: {expected}"


def test_an_account_in_two_files_is_a_problem(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    first = fixtures_dir / "parser-all-accounts.csv"
    second = fixtures_dir / "parser-unmapped.csv"
    rows = read_export(first, fmt).rows + read_export(second, fmt).rows
    mappings = _mappings(rows, accounts)
    with pytest.raises(DataError) as caught:
        summarise(rows, mappings, fmt)
    (problem,) = caught.value.problems
    assert problem.field == "account …2333"
    assert problem.message == f"appears in more than one file: {first}, {second}"


def test_earlier_problems_come_first_and_skip_the_balance_check(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    rows = read_export(fixtures_dir / "parser-defect-balance-break.csv", fmt).rows
    earlier = Problem("bad row", file=Path("x.csv"), line=9)
    mappings = _mappings(rows, accounts)
    with pytest.raises(DataError) as caught:
        summarise(rows, mappings, fmt, earlier=[earlier])
    assert caught.value.problems == (earlier,)


def test_problems_follow_the_validation_order(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    rows = (
        read_export(fixtures_dir / "parser-defect-balance-break.csv", fmt).rows
        + read_export(fixtures_dir / "parser-defect-ambiguous.csv", fmt).rows
    )
    mappings = _mappings(rows, accounts)
    with pytest.raises(DataError) as caught:
        summarise(rows, mappings, fmt)
    assert [p.field for p in caught.value.problems] == ["account …7777", "account …2333"]


# --- User story 3: single-account exports and several files -------------------------------


def _strip_source(record: ImportedTransaction) -> ImportedTransaction:
    return dataclasses.replace(record, source_file=Path("-"), source_line=0)


def test_a_single_account_run_equals_that_accounts_part_of_the_all_accounts_run(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    whole = _run(fixtures_dir, fmt, accounts)
    single = _summarise_fixture(fixtures_dir, "parser-single-account.csv", fmt, accounts)
    (summary,) = single.summaries
    assert summary == next(s for s in whole.summaries if s.account == summary.account)
    subset = [_strip_source(r) for r in whole.records if r.account == summary.account]
    assert [_strip_source(r) for r in single.records] == subset


def test_records_from_two_files_name_their_own_file(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    first = fixtures_dir / "parser-single-account.csv"
    second = fixtures_dir / "parser-single-account-2.csv"
    rows = read_export(first, fmt).rows + read_export(second, fmt).rows
    result = summarise(rows, _mappings(rows, accounts), fmt, files=[first, second])
    by_last4 = {r.last4: r.source_file for r in result.records}
    assert by_last4 == {"2333": first, "4555": second}
    assert len(result.summaries) == 2
    assert result.empty_files == ()


def test_a_file_with_no_rows_is_listed_as_empty(
    fixtures_dir: Path, fmt: ExportFormat, accounts: BookAccounts
) -> None:
    empty = fixtures_dir / "parser-header-only.csv"
    full = fixtures_dir / "parser-single-account.csv"
    rows = read_export(full, fmt).rows
    result = summarise(rows, _mappings(rows, accounts), fmt, files=[empty, full])
    assert result.empty_files == (empty,)
