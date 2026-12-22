import argparse
import hashlib
import io
import logging
import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

import gnucash_importer.cli as cli_module
from fixtures import parser_book as pb
from gnucash_importer.book import BookAccounts, load_book_accounts, load_existing_transactions
from gnucash_importer.cli import main
from gnucash_importer.errors import BookError, Problem
from gnucash_importer.import_write import apply_import
from gnucash_importer.mapping import resolve_account
from gnucash_importer.models import (
    BayesMatch,
    BookAccount,
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationResult,
    ReconciliationStatus,
    RetrospectiveOutcome,
    RetrospectiveReport,
)
from gnucash_importer.parsers.csv_export import read_export
from gnucash_importer.parsers.formats import DEFAULT_FORMATS_RESOURCE, FormatRegistry
from gnucash_importer.summary import AccountSummary, summarise

FIXTURES_DIR = Path(__file__).parent / "fixtures"
FORMATS_FILE = Path(__file__).parents[1] / "src" / "gnucash_importer" / DEFAULT_FORMATS_RESOURCE


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_main_version_prints_and_returns_zero(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip()


def test_main_rejects_unknown_flag() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--bogus"])
    assert exc.value.code == 2


def test_main_without_a_command_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 2
    assert "usage:" in capsys.readouterr().err


def test_read_summarises_an_all_accounts_export(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-all-accounts.csv"
    assert main(["read", str(export), "--book", str(book_path)]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    lines = out.splitlines()
    assert lines[0] == "Format: debit-credit-balance (1 file)"
    assert lines[1] == ""
    assert lines[2].split() == ["Account", "Acct", "Rows", "From", "To", "Opening", "Closing"]
    assert [line.split() for line in lines[3:]] == [
        ["Assets:Bank:Bills", "…4555", "2", "2026-11-06", "2026-11-15", "50.00", "69.75"],
        ["Assets:Bank:Everyday", "…2333", "5", "2026-11-05", "2026-12-17", "1000.00", "1871.50"],
        [
            "Liabilities:Home",
            "Loan",
            "…0111",
            "2",
            "2026-11-20",
            "2026-11-30",
            "-250000.00",
            "-250512.34",
        ],
    ]


def test_read_columns_line_up(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["read", str(fixtures_dir / "parser-all-accounts.csv"), "--book", str(book_path)])
    table = capsys.readouterr().out.splitlines()[2:]
    assert len({len(line) for line in table}) == 1  # right-aligned last column
    acct = table[0].index("Acct")
    assert all(line[acct] == "…" for line in table[1:])


def test_read_changes_no_file(fixtures_dir: Path, book_path: Path) -> None:
    export = fixtures_dir / "parser-all-accounts.csv"
    before = [_sha256(p) for p in (book_path, export, FORMATS_FILE)]
    assert main(["read", str(export), "--book", str(book_path)]) == 0
    assert [_sha256(p) for p in (book_path, export, FORMATS_FILE)] == before


# --- User story 2: defects, skipped accounts, usage errors and privacy ---------------------

DEFECTS = {
    "parser-defect-bad-date.csv": [":2: Date: ", ":3: Date: "],
    "parser-defect-bad-amount.csv": [":2: Debit Amount: ", ":3: Balance: "],
    "parser-defect-both-amounts.csv": [":2: Debit Amount/Credit Amount: both are set"],
    "parser-defect-no-amount.csv": [":2: Debit Amount/Credit Amount: neither is set"],
    "parser-defect-balance-break.csv": [":2-3: account …2333: balance does not follow"],
    "parser-defect-ambiguous.csv": [": account …7777: matches more than one account code"],
    "parser-defect-placeholder.csv": [": account …6777: maps to Assets:Bank, a placeholder"],
    "parser-defect-stale-map.csv": [": account …0666: GnuCash's CSV import account map"],
    "parser-defect-not-utf8.csv": [": not valid UTF-8"],
    "parser-defect-empty.csv": [": the file is empty; format not recognised"],
}


@pytest.mark.parametrize("fixture", sorted(DEFECTS))
def test_each_defect_exits_3_with_located_problems(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str], fixture: str
) -> None:
    export = fixtures_dir / fixture
    assert main(["read", str(export), "--book", str(book_path)]) == 3
    out, err = capsys.readouterr()
    assert out == ""
    lines = err.splitlines()
    expected = DEFECTS[fixture]
    assert len(lines) == len(expected) + 1
    for line, fragment in zip(lines, expected, strict=False):
        assert line.startswith(str(export))
        assert fragment in line
    count = len(expected)
    noun = "problem" if count == 1 else "problems"
    assert lines[-1] == (
        f"{count} {noun}; nothing was read. Fix the export or the GnuCash mapping and run again."
    )


def test_an_unmapped_account_is_skipped_with_a_warning(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-unmapped.csv"
    assert main(["read", str(export), "--book", str(book_path)]) == 0
    out, err = capsys.readouterr()
    assert err == ""
    lines = out.splitlines()
    assert "Assets:Bank:Everyday" in lines[3]
    assert lines[4] == ""
    assert lines[5] == (
        "Warning: account …0888 is not mapped in GnuCash; skipped 2 rows. Map it in GnuCash's "
        "CSV import account map or set its account code to import it."
    )


def test_every_account_unmapped_prints_no_transactions_found(
    tmp_path: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "unmapped.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        "000222000888,01/11/2026,A,1.00,,1.00,,\n",
        encoding="utf-8",
    )
    assert main(["read", str(export), "--book", str(book_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Format: debit-credit-balance (1 file)"
    assert lines[2].startswith("Warning: account …0888 is not mapped in GnuCash; skipped 1 row.")
    assert lines[-1] == "No transactions found."
    assert not any(line.startswith("Account") for line in lines)


@pytest.mark.parametrize("missing", ["export", "book", "directory"])
def test_a_path_that_does_not_open_is_a_usage_error(
    fixtures_dir: Path,
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    missing: str,
) -> None:
    export = fixtures_dir / "parser-all-accounts.csv"
    book = book_path
    if missing == "export":
        export = tmp_path / "nope.csv"
        named = export
    elif missing == "book":
        book = tmp_path / "nope.gnucash"
        named = book
    else:
        book = tmp_path
        named = book
    assert main(["read", str(export), "--book", str(book)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert str(named) in err
    assert err.startswith("gnucash-importer: error: cannot open ")


def test_the_same_file_twice_is_a_data_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    assert main(["read", export, export, "--book", str(book_path)]) == 3
    err = capsys.readouterr().err
    assert f"account …2333: appears in more than one file: {export}, {export}" in err


def test_two_files_sharing_an_account_is_a_data_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = str(fixtures_dir / "parser-all-accounts.csv")
    second = str(fixtures_dir / "parser-unmapped.csv")
    assert main(["read", first, second, "--book", str(book_path)]) == 3
    err = capsys.readouterr().err
    assert f"account …2333: appears in more than one file: {first}, {second}" in err


def test_problems_from_several_files_are_reported_together(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = [
        str(fixtures_dir / f) for f in ("parser-defect-empty.csv", "parser-defect-not-utf8.csv")
    ]
    assert main(["read", *files, "--book", str(book_path)]) == 3
    err = capsys.readouterr().err.splitlines()
    assert err[0].startswith(files[0])
    assert err[1].startswith(files[1])
    assert err[2].startswith("2 problems;")


def test_a_book_that_is_not_a_book_is_a_data_error(
    fixtures_dir: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-all-accounts.csv"
    assert main(["read", str(export), "--book", str(export)]) == 3
    assert "not a GnuCash XML book" in capsys.readouterr().err


FIXTURE_ACCOUNT_NUMBERS = [
    pb.EVERYDAY_NUMBER,
    pb.BILLS_NUMBER,
    pb.AMBIGUOUS_NUMBER,
    pb.HOME_LOAN_NUMBER,
    pb.STALE_NUMBER,
    pb.PLACEHOLDER_NUMBER,
    pb.UNMAPPED_NUMBER,
]


@pytest.mark.parametrize("fixture", sorted(p.name for p in FIXTURES_DIR.glob("parser*.csv")))
def test_no_full_account_number_is_ever_shown_or_logged(
    book_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
    fixture: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    main(["read", str(FIXTURES_DIR / fixture), "--book", str(book_path)])
    out, err = capsys.readouterr()
    logged = "\n".join(record.getMessage() for record in caplog.records)
    for number in FIXTURE_ACCOUNT_NUMBERS:
        for text in (out, err, logged):
            assert number not in text


# --- User story 3: single-account exports and several files -------------------------------


def test_two_single_account_files_are_summarised_together(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    files = [
        str(fixtures_dir / f) for f in ("parser-single-account.csv", "parser-single-account-2.csv")
    ]
    assert main(["read", *files, "--book", str(book_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Format: debit-credit-balance (2 files)"
    assert [line.split()[0] for line in lines[3:]] == ["Assets:Bank:Bills", "Assets:Bank:Everyday"]


def test_a_header_only_file_among_others_is_a_notice(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = str(fixtures_dir / "parser-header-only.csv")
    full = str(fixtures_dir / "parser-single-account.csv")
    assert main(["read", empty, full, "--book", str(book_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Format: debit-credit-balance (2 files)"
    assert lines[1] == f"{empty}: no transactions found"
    assert lines[-1].split()[0] == "Assets:Bank:Everyday"


def test_a_header_only_file_alone_finds_no_transactions(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    empty = str(fixtures_dir / "parser-header-only.csv")
    assert main(["read", empty, "--book", str(book_path)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[:2] == ["Format: debit-credit-balance (1 file)", f"{empty}: no transactions found"]
    assert lines[-1] == "No transactions found."


# --- User story 4: --formats, --format and --account --------------------------------------

TEST_FORMATS = FIXTURES_DIR / "parser-test-formats.toml"


def test_naming_the_format_gives_the_same_output_as_recognising_it(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    assert main(["read", export, "--book", str(book_path)]) == 0
    recognised = capsys.readouterr().out
    assert main(["read", export, "--book", str(book_path), "--format", "debit-credit-balance"]) == 0
    assert capsys.readouterr().out == recognised


def test_a_format_with_no_account_or_balance_reads_with_a_named_account(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-no-account-no-balance.csv")
    args = ["read", export, "--book", str(book_path), "--formats", str(TEST_FORMATS)]
    assert main([*args, "--account", "Assets:Bank:Everyday"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Format: signed-no-account (1 file)"
    assert lines[3].split() == [
        "Assets:Bank:Everyday",
        "-",
        "3",
        "2026-11-01",
        "2026-11-07",
        "n/a",
        "n/a",
    ]


def test_a_format_with_no_account_column_needs_account(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-no-account-no-balance.csv")
    args = ["read", export, "--book", str(book_path), "--formats", str(TEST_FORMATS)]
    assert main(args) == 3
    assert "--account: this format has no account column" in capsys.readouterr().err


def test_account_with_a_format_that_has_an_account_column_is_a_usage_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    assert main(["read", export, "--book", str(book_path), "--account", "Assets:Bank:Bills"]) == 2
    err = capsys.readouterr().err
    assert err.startswith("gnucash-importer: error: --account")
    assert "debit-credit-balance has an account column" in err


def test_an_unknown_format_name_is_a_usage_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    assert main(["read", export, "--book", str(book_path), "--format", "nope"]) == 2
    assert 'unknown format "nope"; supported formats: debit-credit-balance' in (
        capsys.readouterr().err
    )


def test_a_named_format_whose_columns_are_missing_is_a_data_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    args = ["read", export, "--book", str(book_path), "--formats", str(TEST_FORMATS)]
    assert main([*args, "--format", "signed-no-account", "--account", "Assets:Bank:Bills"]) == 3
    err = capsys.readouterr().err
    assert f"{export}: missing columns for format signed-no-account: " in err


def test_an_unknown_header_lists_the_supported_formats(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-unknown-header.csv")
    assert main(["read", export, "--book", str(book_path)]) == 3
    assert capsys.readouterr().err.startswith(
        f"{export}: header matches no supported format; supported formats: debit-credit-balance"
    )


def test_files_in_different_formats_are_a_data_error(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    first = str(fixtures_dir / "parser-all-accounts.csv")
    second = str(fixtures_dir / "parser-no-account-no-balance.csv")
    args = ["read", first, second, "--book", str(book_path), "--formats", str(TEST_FORMATS)]
    assert main(args) == 3
    err = capsys.readouterr().err.splitlines()
    assert (
        err[0]
        == f"{first}: in format debit-credit-balance; all files in a run must share one format"
    )
    assert (
        err[1] == f"{second}: in format signed-no-account; all files in a run must share one format"
    )


def test_a_format_with_no_account_column_takes_one_file(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-no-account-no-balance.csv")
    args = ["read", export, export, "--book", str(book_path), "--formats", str(TEST_FORMATS)]
    assert main([*args, "--account", "Assets:Bank:Everyday"]) == 3
    assert (
        "format signed-no-account has no account column, so a run takes one file; got 2"
        in capsys.readouterr().err
    )


def test_an_invalid_formats_file_stops_before_any_export_is_read(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-defect-not-utf8.csv")
    formats = fixtures_dir / "parser-formats-invalid-unknown-key.toml"
    assert main(["read", export, "--book", str(book_path), "--formats", str(formats)]) == 3
    err = capsys.readouterr().err.splitlines()
    assert err == [
        f'{formats}: format "mine": colour: unknown setting',
        "1 problem; nothing was read. Fix the export or the GnuCash mapping and run again.",
    ]


def test_a_missing_formats_file_is_a_usage_error(
    fixtures_dir: Path, book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-all-accounts.csv")
    missing = tmp_path / "nope.toml"
    assert main(["read", export, "--book", str(book_path), "--formats", str(missing)]) == 2
    assert f"cannot open formats file {missing}" in capsys.readouterr().err


# --- Polish: performance (SC-005) ---------------------------------------------------------

PERFORMANCE_ROWS = 5_000
PERFORMANCE_LIMIT_SECONDS = 5.0


def test_five_thousand_rows_are_read_and_summarised_in_under_5_seconds(
    tmp_path: Path, book_path: Path
) -> None:
    balance = Decimal("0.00")
    lines = []
    for day in range(PERFORMANCE_ROWS):  # oldest first, then reversed to newest first
        amount = Decimal(day % 97) + Decimal("0.25")
        balance += amount
        when = date(2020, 1, 1) + timedelta(days=day)
        lines.append(f"{pb.EVERYDAY_NUMBER},{when:%d/%m/%Y},SHOP {day},,{amount},{balance},POS,")
    export = tmp_path / "big.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        + "\n".join(reversed(lines))
        + "\n",
        encoding="utf-8",
    )
    accounts = load_book_accounts(book_path)  # the book load is excluded (SC-005)
    (fmt,) = FormatRegistry.load(None).formats
    started = time.perf_counter()
    rows = read_export(export, fmt).rows
    mappings = {
        value: resolve_account(value or "", accounts) for value in {r.account_value for r in rows}
    }
    result = summarise(rows, mappings, fmt)
    elapsed = time.perf_counter() - started
    assert len(result.records) == PERFORMANCE_ROWS
    assert elapsed < PERFORMANCE_LIMIT_SECONDS


def _duplicate_preview_export(tmp_path: Path) -> Path:
    """Three rows against the book's single "Opening balance" split (2026-11-01, AUD 100.00):

    a non-matching amount (NEW), a same-amount/same-window row with a different narrative
    (POSSIBLE_DUPLICATE), and an exact amount/date/description match (DUPLICATE). Newest-first,
    matching the shipped format's row order; records are then processed oldest-source-line
    first (Groceries, Totally different, Opening balance), so the possible duplicate is
    classified before the split it shares is consumed by the exact match.
    """
    export = tmp_path / "import-preview.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.EVERYDAY_NUMBER},20/11/2026,Groceries,25.00,,1175.00,,\n"
        f"{pb.EVERYDAY_NUMBER},02/11/2026,Totally Different Narrative,,100.00,1200.00,,\n"
        f"{pb.EVERYDAY_NUMBER},01/11/2026,Opening balance,,100.00,1100.00,,\n",
        encoding="utf-8",
    )
    return export


def test_import_preview_reports_duplicate_classifications(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    # Exit 4: the unaccepted possible duplicate is a real export row the book does not have
    # yet, so the book/bank balances disagree until it is written or accepted (FR-011).
    assert main(["import", str(export), "--book", str(book_path)]) == 4
    out = capsys.readouterr().out
    assert "NEW: 1" in out
    assert "DUPLICATE: 1" in out
    assert "POSSIBLE_DUPLICATE: 1" in out
    assert f"{export}:3" in out  # "Totally Different Narrative" is the possible duplicate
    assert "online_id n/a" in out  # the book fixture's split carries no online_id slot


def test_import_preview_never_prints_more_than_the_last_4_of_an_online_id(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "0000000000" not in out  # no full account or split GUID ever appears
    assert pb.EVERYDAY_GUID not in out


def test_import_accepts_a_possible_duplicate_by_source_file_and_line(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--accept-possible-duplicate",
                f"{export}:3",
            ]
        )
        == 0
    )
    assert capsys.readouterr().err == ""


def test_import_rejects_an_accept_target_that_is_not_a_possible_duplicate_from_this_run(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--accept-possible-duplicate",
                f"{export}:4",  # line 4 is the DUPLICATE row, never a possible duplicate
            ]
        )
        == 2
    )
    out, err = capsys.readouterr()
    assert out == ""
    assert "does not match a possible duplicate" in err


def test_import_rejects_a_malformed_accept_target(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--accept-possible-duplicate",
                "nope",
            ]
        )
        == 2
    )
    assert "expected SOURCE_FILE:LINE" in capsys.readouterr().err


def test_import_apply_writes_new_rows_and_reports_the_backup(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "apply-clean.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Wrote 1 transaction(s); backup at" in out
    backups = list(book_path.parent.glob(f"{book_path.name}.bak*"))
    assert len(backups) == 1


# --- T065: preexisting mismatch remains allowed for apply --------------------


def test_import_apply_allows_preexisting_mismatch_when_no_mismatch_is_introduced(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "apply-preexisting-mismatch.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n"
        f"{pb.BILLS_NUMBER},12/11/2026,Fee,20.00,,0.00,,\n",
        encoding="utf-8",
    )
    before_transactions = load_existing_transactions(book_path)

    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Assets:Bank:Bills: MISMATCH, difference -20.00" in out
    assert "preexisting difference -20.00, introduced 0.00" in out
    assert "Wrote 2 transaction(s); backup at" in out

    after_transactions = load_existing_transactions(book_path)
    assert len(after_transactions) == len(before_transactions) + 2
    backups = list(book_path.parent.glob(f"{book_path.name}.bak*"))
    assert len(backups) == 1


def test_import_apply_is_blocked_by_an_introduced_mismatch(book_path: Path, tmp_path: Path) -> None:
    export = _duplicate_preview_export(tmp_path)
    before = book_path.read_bytes()
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 4
    assert book_path.read_bytes() == before  # nothing written


def test_import_apply_post_write_mismatch_keeps_written_rows(
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    export = tmp_path / "apply-post-write-mismatch.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,SER57\n",
        encoding="utf-8",
    )
    before_transactions = load_existing_transactions(book_path)
    real_reconcile_all = cli_module._reconcile_all
    reconcile_calls = 0

    def disagree_after_write(
        summaries: Sequence[AccountSummary],
        existing: Sequence[ExistingTransaction],
        to_write: Sequence[ImportedTransaction],
    ) -> list[ReconciliationResult]:
        nonlocal reconcile_calls
        reconcile_calls += 1
        pre_write = real_reconcile_all(summaries, existing, to_write)
        if reconcile_calls == 1:
            return pre_write
        (changed,) = (
            replace(
                result,
                status=ReconciliationStatus.MISMATCH,
                difference=Decimal("1.00"),
                introduced_difference=Decimal("1.00"),
            )
            for result in pre_write
        )
        return [changed]

    monkeypatch.setattr(cli_module, "_reconcile_all", disagree_after_write)

    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 4
    err = capsys.readouterr().err
    assert "post-write reconciliation mismatch" in err
    assert "written transactions remain" in err

    after_transactions = load_existing_transactions(book_path)
    assert len(after_transactions) == len(before_transactions) + 1
    assert any(
        split.online_id == "SER57"
        for transaction in after_transactions
        for split in transaction.splits
    )


def test_correction_deltas_skips_a_match_whose_transaction_is_outside_the_export_window() -> None:
    """The amount-mismatch tier allows up to POSSIBLE_DUPLICATE_DAYS of date drift, so the
    matched transaction can land after the account's own export window (`summary.latest`).
    `reconcile_account`'s real `_book_balance(through=...)` would never count such a
    transaction, so the preview must not add its delta either."""
    account = BookAccount(
        guid="acct-1",
        full_name="Assets:Bank:Everyday",
        account_type="BANK",
        code=None,
        placeholder=False,
    )
    in_window = ExistingTransaction(
        guid="txn-in", date=date(2026, 11, 1), description="Opening balance", splits=()
    )
    out_of_window = ExistingTransaction(
        guid="txn-out", date=date(2026, 11, 5), description="Opening balance", splits=()
    )
    summary = AccountSummary(
        account=account,
        last4=None,
        count=1,
        earliest=date(2026, 11, 1),
        latest=date(2026, 11, 2),
        opening_balance=None,
        closing_balance=None,
    )

    def mismatch(transaction_guid: str) -> DuplicateResult:
        incoming = ImportedTransaction(
            account=account,
            last4=None,
            date=date(2026, 11, 1),
            amount=Decimal("99.50"),
            narrative="Opening balance",
            bank_category=None,
            bank_id=None,
            balance_after=None,
            format_name="debit-credit-balance",
            source_file=Path("export.csv"),
            source_line=1,
        )
        split = ExistingSplit(
            guid="split-1",
            account_guid=account.guid,
            amount=Decimal("100.00"),
            reconciled_state="n",
            reconciled_date=None,
            online_id=None,
        )
        return DuplicateResult(
            classification=DuplicateClassification.AMOUNT_MISMATCH,
            incoming=incoming,
            matched_splits=(split,),
            reason="amount differs",
            matched_transaction_guid=transaction_guid,
        )

    in_window_result = mismatch("txn-in")
    out_of_window_result = mismatch("txn-out")

    deltas = cli_module._correction_deltas(
        (in_window_result, out_of_window_result), (in_window, out_of_window), (summary,)
    )

    assert len(deltas) == 1
    assert deltas[0].amount == Decimal("-0.50")


# --- T009-T012: --allow-imbalance-adjustment ---


def test_import_apply_without_the_flag_still_blocks_on_amount_mismatch(
    fixtures_dir: Path, book_path: Path
) -> None:
    export = fixtures_dir / "parser-amount-mismatch.csv"
    before = book_path.read_bytes()
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 4
    assert book_path.read_bytes() == before  # nothing written


def test_import_apply_with_the_flag_corrects_the_matched_split(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-amount-mismatch.csv"
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--allow-imbalance-adjustment",
            ]
        )
        == 0
    )
    capsys.readouterr()

    everyday = next(
        account
        for account in load_book_accounts(book_path).by_guid.values()
        if account.full_name == "Assets:Bank:Everyday"
    )
    opening_transactions = [
        transaction
        for transaction in load_existing_transactions(book_path)
        if transaction.description == "Opening balance"
    ]
    assert len(opening_transactions) == 1
    (opening_split,) = [
        split for split in opening_transactions[0].splits if split.account_guid == everyday.guid
    ]
    assert opening_split.amount == Decimal("99.50")


def test_allow_imbalance_adjustment_has_no_effect_with_no_candidates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "apply-clean.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )

    from fixtures.parser_book import write_book

    book_without_flag = write_book(tmp_path / "book-without-flag.gnucash", gzip=True)
    rc_without_flag = main(["import", str(export), "--book", str(book_without_flag), "--apply"])
    out_without_flag = capsys.readouterr().out

    book_with_flag = write_book(tmp_path / "book-with-flag.gnucash", gzip=True)
    rc_with_flag = main(
        [
            "import",
            str(export),
            "--book",
            str(book_with_flag),
            "--apply",
            "--allow-imbalance-adjustment",
        ]
    )
    out_with_flag = capsys.readouterr().out

    assert rc_without_flag == rc_with_flag == 0

    def _strip_backup_path(out: str) -> str:
        return out.split("backup at")[0]

    assert _strip_backup_path(out_without_flag) == _strip_backup_path(out_with_flag)


def test_import_apply_post_write_mismatch_keeps_the_correction(
    fixtures_dir: Path,
    book_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    export = fixtures_dir / "parser-amount-mismatch.csv"
    real_reconcile_all = cli_module._reconcile_all
    reconcile_calls = 0

    def disagree_after_write(
        summaries: Sequence[AccountSummary],
        existing: Sequence[ExistingTransaction],
        to_write: Sequence[ImportedTransaction],
    ) -> list[ReconciliationResult]:
        nonlocal reconcile_calls
        reconcile_calls += 1
        pre_write = real_reconcile_all(summaries, existing, to_write)
        if reconcile_calls == 1:
            return pre_write
        (changed,) = (
            replace(
                result,
                status=ReconciliationStatus.MISMATCH,
                difference=Decimal("1.00"),
                introduced_difference=Decimal("1.00"),
            )
            for result in pre_write
        )
        return [changed]

    monkeypatch.setattr(cli_module, "_reconcile_all", disagree_after_write)

    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--allow-imbalance-adjustment",
            ]
        )
        == 4
    )
    err = capsys.readouterr().err
    assert "post-write reconciliation mismatch" in err
    assert "written transactions remain" in err

    everyday = next(
        account
        for account in load_book_accounts(book_path).by_guid.values()
        if account.full_name == "Assets:Bank:Everyday"
    )
    opening_transactions = [
        transaction
        for transaction in load_existing_transactions(book_path)
        if transaction.description == "Opening balance"
    ]
    assert len(opening_transactions) == 1
    (opening_split,) = [
        split for split in opening_transactions[0].splits if split.account_guid == everyday.guid
    ]
    assert opening_split.amount == Decimal("99.50")  # the correction was not rolled back


# --- T016-T018: AMOUNT_MISMATCH preview and success reporting -----------------------------


def test_import_preview_lists_each_amount_mismatch_candidate(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-amount-mismatch.csv"
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "AMOUNT_MISMATCH: 1" in out
    assert "Assets:Bank:Everyday  old 100.00 -> new 99.50" in out


def test_successful_adjusted_apply_names_every_corrected_account(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = fixtures_dir / "parser-amount-mismatch.csv"
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--allow-imbalance-adjustment",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Wrote 0 transaction(s); backup at" in out
    assert "corrected Assets:Bank:Everyday: 100.00 -> 99.50" in out


def test_amount_mismatch_output_never_leaks_more_than_the_last_4_of_an_online_id_or_account_number(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The amount-mismatch preview and success lines name the book account path, never the

    bank's own account number (Constitution V, FR-008): the fixture CSV's full bank account
    number must not leak even though it drives the match against the book's existing split."""
    export = fixtures_dir / "parser-amount-mismatch.csv"
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--allow-imbalance-adjustment",
            ]
        )
        == 0
    )
    out, err = capsys.readouterr()
    assert pb.EVERYDAY_NUMBER not in out
    assert pb.EVERYDAY_NUMBER not in err
    assert "Assets:Bank:Everyday" in out  # the book account path is not sensitive


@pytest.mark.parametrize("command", ["import", "reconcile"])
def test_apply_commands_refuse_a_locked_book(
    command: str,
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if command == "import":
        export = tmp_path / "locked-import.csv"
        export.write_text(
            "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
            f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,SERLOCK\n",
            encoding="utf-8",
        )
        lock_message = "close it before --apply"
    else:
        export = _imported_row_export(tmp_path, "locked-reconcile-import.csv")
        assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
        capsys.readouterr()
        lock_message = "close it before reconcile"

    Path(f"{book_path}.lock").write_bytes(b"")
    assert main([command, str(export), "--book", str(book_path), "--apply"]) == 2
    _out, err = capsys.readouterr()
    assert "GnuCash has the book open or locked" in err
    assert lock_message in err


def test_import_preview_reports_reconciliation_agreement_and_mismatch(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "reconcile-preview.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n"
        f"{pb.BILLS_NUMBER},12/11/2026,Fee,20.00,,0.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path)]) == 0
    out = capsys.readouterr().out
    assert "Liabilities:Home Loan: AGREE, difference 0.00" in out
    assert "Assets:Bank:Bills: MISMATCH, difference -20.00" in out
    assert "preexisting difference -20.00, introduced 0.00" in out


def test_import_preview_reports_reconciliation_unavailable_without_a_balance_column(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-no-account-no-balance.csv")
    assert (
        main(
            [
                "import",
                export,
                "--book",
                str(book_path),
                "--formats",
                str(TEST_FORMATS),
                "--account",
                "Assets:Bank:Everyday",
            ]
        )
        == 0
    )
    assert "Assets:Bank:Everyday: reconciliation unavailable" in capsys.readouterr().out


# --- User story 5: reconcile command --------------------------------------------------------


def _imported_row_export(tmp_path: Path, name: str) -> Path:
    """One Home Loan row with a bank id, so a prior `import --apply` gives its split an
    `online_id` that a later `reconcile` run can match by bank transaction id (D-004)."""
    export = tmp_path / name
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,SER1\n",
        encoding="utf-8",
    )
    return export


def test_reconcile_preview_marks_nothing_and_previews_agreement(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _imported_row_export(tmp_path, "import.csv")
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()
    before = book_path.read_bytes()
    assert main(["reconcile", str(export), "--book", str(book_path)]) == 0
    out = capsys.readouterr().out
    assert "Liabilities:Home Loan: AGREE, 1 split(s) to mark reconciled" in out
    assert book_path.read_bytes() == before  # preview only, nothing written


def test_reconcile_preview_unavailable_without_a_balance_column(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = str(fixtures_dir / "parser-no-account-no-balance.csv")
    assert (
        main(
            [
                "reconcile",
                export,
                "--book",
                str(book_path),
                "--formats",
                str(TEST_FORMATS),
                "--account",
                "Assets:Bank:Everyday",
            ]
        )
        == 0
    )
    assert "Assets:Bank:Everyday: reconciliation unavailable" in capsys.readouterr().out


def test_reconcile_agree_with_no_candidates_prints_apply_no_splits(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "reconcile-no-candidates.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.BILLS_NUMBER},12/11/2026,Fee,20.00,,0.00,,\n",
        encoding="utf-8",
    )

    assert main(["reconcile", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Assets:Bank:Bills: AGREE, 0 split(s) to mark reconciled" in out
    assert "No splits to mark reconciled." in out


def test_reconcile_apply_marks_only_the_tool_imported_split(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _imported_row_export(tmp_path, "import.csv")
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()
    assert main(["reconcile", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Marked 1 split(s) reconciled; backup at" in out
    home_loan = next(
        account
        for account in load_book_accounts(book_path).by_guid.values()
        if account.full_name == "Liabilities:Home Loan"
    )
    (marked_split,) = [
        split
        for transaction in load_existing_transactions(book_path)
        for split in transaction.splits
        if split.account_guid == home_loan.guid and split.online_id == "SER1"
    ]
    assert marked_split.reconciled_state == "y"
    assert marked_split.reconciled_date == date(2026, 11, 10)
    # the pre-existing, unrelated "Opening balance" split on Everyday is untouched (option B)
    everyday = next(
        account
        for account in load_book_accounts(book_path).by_guid.values()
        if account.full_name == "Assets:Bank:Everyday"
    )
    (opening_split,) = [
        split
        for transaction in load_existing_transactions(book_path)
        for split in transaction.splits
        if split.account_guid == everyday.guid
    ]
    assert opening_split.reconciled_state == "n"


def test_import_preview_warns_when_a_bank_id_matches_a_different_account(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A later row mapped to Everyday, carrying Home Loan's already-written bank id, is
    reported as a probable account mis-mapping rather than silently imported as NEW."""
    first = _imported_row_export(tmp_path, "import.csv")
    assert main(["import", str(first), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()

    second = tmp_path / "mismapped.csv"
    second.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.EVERYDAY_NUMBER},20/11/2026,Unrelated Purchase,30.00,,1070.00,,SER1\n",
        encoding="utf-8",
    )

    main(["import", str(second), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "NEW: 1" in out
    assert "Probable account mis-mappings" in out
    assert "mapped to Assets:Bank:Everyday" in out
    assert "Liabilities:Home Loan" in out


LONG_ONLINE_ID = "SERIALNUMBER7890"


def test_import_preview_masks_an_online_id_that_has_a_real_value(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A matched split's online_id is truncated to its last 4 characters, not just the "n/a"

    case `test_import_preview_never_prints_more_than_the_last_4_of_an_online_id` covers: this
    gives the book fixture's Home Loan split a real bank id (via a prior `import --apply`),
    then matches a second row against it as a possible duplicate (FR-008)."""
    first = tmp_path / "apply-with-online-id.csv"
    first.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,{LONG_ONLINE_ID}\n",
        encoding="utf-8",
    )
    assert main(["import", str(first), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()
    second = tmp_path / "preview-possible-duplicate.csv"
    second.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},11/11/2026,Different Narrative,50.00,,-100.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(second), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "POSSIBLE_DUPLICATE: 1" in out
    assert "online_id …7890" in out
    assert LONG_ONLINE_ID not in out
    assert "SERIALNUMBER" not in out


def test_reconciliation_preview_account_label_is_the_book_account_path_not_a_bank_number(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reconciliation preview labels each row with `account.full_name`, the account's

    GnuCash chart-of-accounts path (e.g. "Liabilities:Home Loan"); this is the user's own
    account naming, not a bank account number, so FR-008's masking does not apply to it."""
    export = tmp_path / "reconcile-preview-label.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path)]) == 0
    out = capsys.readouterr().out
    assert "Liabilities:Home Loan: AGREE, difference 0.00" in out


FIXTURE_GUIDS = [
    pb.EVERYDAY_GUID,
    pb.BILLS_GUID,
    pb.HOME_LOAN_GUID,
    pb.OLD_SAVINGS_GUID,
    pb.SPARE_GUID,
    pb.SHARES_GUID,
    pb.LOT_GUID,
    pb.IMBALANCE_GUID,
    pb.DELETED_GUID,
]


def test_no_full_account_guid_leaks_across_import_and_reconcile_commands(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No known fixture account GUID ever reaches stdout across a run that exercises

    duplicate detection, reconciliation preview, apply and the reconcile command."""
    export = _duplicate_preview_export(tmp_path)
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    for guid in FIXTURE_GUIDS:
        assert guid not in out

    apply_export = tmp_path / "apply-clean.csv"
    apply_export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,SER1\n",
        encoding="utf-8",
    )
    assert main(["import", str(apply_export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    for guid in FIXTURE_GUIDS:
        assert guid not in out

    assert main(["reconcile", str(apply_export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    for guid in FIXTURE_GUIDS:
        assert guid not in out


def test_no_full_account_guid_or_online_id_is_logged(
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """DEBUG log records from an `import`/`reconcile` run never carry a full account GUID or

    a full online_id, matching the FR-008/contracts/cli.md output-privacy guarantee for log
    output as well as stdout."""
    caplog.set_level(logging.DEBUG)
    export = tmp_path / "logged-apply.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,{LONG_ONLINE_ID}\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()
    main(["reconcile", str(export), "--book", str(book_path), "--apply"])
    capsys.readouterr()
    logged = "\n".join(record.getMessage() for record in caplog.records)
    for guid in FIXTURE_GUIDS:
        assert guid not in logged
    assert LONG_ONLINE_ID not in logged


def test_reconcile_never_marks_a_possible_duplicate(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _duplicate_preview_export(tmp_path)
    before = book_path.read_bytes()
    main(["reconcile", str(export), "--book", str(book_path), "--apply"])
    capsys.readouterr()
    # Everyday's only existing split has no online_id, so nothing here is a bank-id match;
    # the possible duplicate and the amount/date/description duplicate are never candidates.
    assert book_path.read_bytes() == before


# --- T067: existing-transaction read errors use the CLI data-error path -------


@pytest.mark.parametrize("command", ["import", "reconcile"])
def test_existing_transaction_book_error_is_reported_as_data_error(
    command: str,
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    if command == "import":
        export = tmp_path / "data-error-import.csv"
    else:
        export = tmp_path / "data-error-reconcile.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,SER-ERR\n",
        encoding="utf-8",
    )

    def fail_book_read(_path: Path) -> tuple[ExistingTransaction, ...]:
        raise BookError([Problem("malformed existing transaction", file=book_path)])

    monkeypatch.setattr(cli_module, "load_existing_transactions", fail_book_read)

    assert main([command, str(export), "--book", str(book_path)]) == 3
    err = capsys.readouterr().err
    assert "malformed existing transaction" in err
    assert "1 problem" in err


# --- 004: transfer pairing and categorisation rules ---------------------------------------

_TRANSFER_PAIR_HEADER = (
    "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
)


def test_import_preview_lists_an_unambiguous_transfer_pair(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "transfer-pair.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "Transfer pairs:" in out
    assert "  Assets:Bank:Everyday 2026-11-10 <-> Assets:Bank:Bills 2026-11-11  50.00" in out
    assert "Ambiguous transfer candidates:" not in out


def test_import_preview_lists_ambiguous_transfer_candidates(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "transfer-ambiguous.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,Transfer to Bills again,50.00,,0.00,,\n"
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "Ambiguous transfer candidates:" in out
    assert "Transfer pairs:" not in out
    assert f"{export}:2" in out
    assert f"{export}:3" in out
    assert f"{export}:4" in out


def test_transfer_preview_never_prints_a_raw_account_number(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "transfer-ambiguous.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,Transfer to Bills again,50.00,,0.00,,\n"
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert pb.EVERYDAY_NUMBER not in out
    assert pb.BILLS_NUMBER not in out


def test_import_apply_writes_exactly_one_transaction_for_a_pair_and_excludes_duplicates(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pair's two legs are written as one transaction with a real split in each account

    (never through Imbalance), and a row the existing online_id-free duplicate matching
    already classifies DUPLICATE (an exact repeat of the book's own "Opening balance" split)
    is never offered to pairing in the first place."""
    export = tmp_path / "transfer-apply.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.EVERYDAY_NUMBER},01/11/2026,Opening balance,,100.00,100.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    before = load_existing_transactions(book_path)
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "DUPLICATE: 1" in out
    assert "Wrote 1 transaction(s); backup at" in out

    accounts = load_book_accounts(book_path).by_guid.values()
    everyday = next(a for a in accounts if a.full_name == "Assets:Bank:Everyday")
    bills = next(a for a in accounts if a.full_name == "Assets:Bank:Bills")
    after = load_existing_transactions(book_path)
    assert len(after) == len(before) + 1
    (pair_txn,) = [t for t in after if t.description == "Transfer to Bills"]
    guids = {split.account_guid for split in pair_txn.splits}
    assert guids == {everyday.guid, bills.guid}
    assert pb.IMBALANCE_GUID not in guids


def test_import_rerun_classifies_a_written_pairs_rows_as_duplicate(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #17: a transfer pair written in one run is never re-entered as "already in book"

    the second time the same export is imported; the existing online_id-free duplicate
    matching in duplicate.py classifies both legs DUPLICATE, and nothing further is written."""
    export = tmp_path / "transfer-rerun.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    capsys.readouterr()
    after_first = load_existing_transactions(book_path)

    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "DUPLICATE: 2" in out
    assert "Transfer pairs:" not in out
    assert "Wrote 0 transaction(s)" in out

    after_second = load_existing_transactions(book_path)
    assert len(after_second) == len(after_first)


def test_import_pairs_legs_arriving_in_two_different_files_in_one_run(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file1 = tmp_path / "transfer-leg-everyday.csv"
    file1.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,Transfer to Bills,50.00,,50.00,,\n",
        encoding="utf-8",
    )
    file2 = tmp_path / "transfer-leg-bills.csv"
    file2.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(file1), str(file2), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Transfer pairs:" in out
    assert "Wrote 1 transaction(s); backup at" in out


def test_import_preview_reports_uncategorised_count_without_rules(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "unpaired.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER + f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path)])
    out = capsys.readouterr().out
    assert "Uncategorised (no rule, no transfer pair): 1" in out
    assert "Rule matches:" not in out


def test_import_apply_without_rules_routes_an_unpaired_row_to_imbalance(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "apply-unpaired.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER + f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 0
    out = capsys.readouterr().out
    assert "Uncategorised (no rule, no transfer pair): 1" in out
    assert "Wrote 1 transaction(s); backup at" in out
    payment = next(t for t in load_existing_transactions(book_path) if t.description == "Payment")
    assert any(split.account_guid == pb.IMBALANCE_GUID for split in payment.splits)


def test_import_rules_path_that_does_not_exist_is_a_usage_error(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "apply-clean.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER + f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )
    missing = tmp_path / "nope.toml"
    assert main(["import", str(export), "--book", str(book_path), "--rules", str(missing)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert f"cannot open rules file {missing}" in err


def test_import_rules_file_malformed_toml_exits_3_and_writes_nothing(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "grocery.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,GREENFIELD GROCER 0441,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules-bad.toml"
    rules.write_text("not valid toml [[[", encoding="utf-8")
    before = book_path.read_bytes()
    assert (
        main(["import", str(export), "--book", str(book_path), "--apply", "--rules", str(rules)])
        == 3
    )
    assert book_path.read_bytes() == before


def test_import_rules_file_with_one_bad_account_blocks_even_though_another_rule_would_match(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "grocery.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,GREENFIELD GROCER 0441,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules-mixed.toml"
    rules.write_text(
        '[[rule]]\npattern = "GREENFIELD GROCER"\naccount = "Assets:Bank:Spare"\n\n'
        '[[rule]]\npattern = "ANYTHING"\naccount = "Expenses:Does:Not:Exist"\n',
        encoding="utf-8",
    )
    before = book_path.read_bytes()
    assert (
        main(["import", str(export), "--book", str(book_path), "--apply", "--rules", str(rules)])
        == 3
    )
    err = capsys.readouterr().err
    assert "Expenses:Does:Not:Exist" in err
    assert "not an account in the book" in err
    assert book_path.read_bytes() == before


def test_import_a_valid_rule_routes_the_matching_row_away_from_imbalance(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "grocery.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,GREENFIELD GROCER 0441,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rule]]\npattern = "GREENFIELD GROCER"\naccount = "Assets:Bank:Spare"\n',
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path), "--rules", str(rules)])
    out = capsys.readouterr().out
    assert "Rule matches:" in out
    assert 'matched "GREENFIELD GROCER" -> Assets:Bank:Spare' in out
    assert "Uncategorised (no rule, no transfer pair): 0" in out

    assert (
        main(["import", str(export), "--book", str(book_path), "--apply", "--rules", str(rules)])
        == 0
    )
    capsys.readouterr()
    grocery_txn = next(
        t
        for t in load_existing_transactions(book_path)
        if t.description == "GREENFIELD GROCER 0441"
    )
    assert any(split.account_guid == pb.SPARE_GUID for split in grocery_txn.splits)


def test_import_uncategorised_count_reflects_mixed_rule_matches(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "mixed.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},13/11/2026,Unrelated Purchase,10.00,,65.50,,\n"
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,GREENFIELD GROCER 0441,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rule]]\npattern = "GREENFIELD GROCER"\naccount = "Assets:Bank:Spare"\n',
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path), "--rules", str(rules)])
    out = capsys.readouterr().out
    assert "Uncategorised (no rule, no transfer pair): 1" in out


def test_rule_match_preview_never_prints_a_raw_account_number(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "grocery.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,GREENFIELD GROCER 0441,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rule]]\npattern = "GREENFIELD GROCER"\naccount = "Assets:Bank:Spare"\n',
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book_path), "--rules", str(rules)])
    out = capsys.readouterr().out
    assert pb.EVERYDAY_NUMBER not in out


def test_transfer_pairing_wins_over_a_matching_rule(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A row that is both an unambiguous transfer-pair candidate and a rule match is paired,

    never rule-routed (pairing priority, research.md D-001): the pair is written through its
    two real-account splits, never through the rule's target account."""
    export = tmp_path / "transfer-vs-rule.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},10/11/2026,TRANSFER SPECIAL,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},11/11/2026,Transfer from Everyday,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rule]]\npattern = "TRANSFER SPECIAL"\naccount = "Assets:Bank:Spare"\n',
        encoding="utf-8",
    )
    assert (
        main(["import", str(export), "--book", str(book_path), "--apply", "--rules", str(rules)])
        == 0
    )
    out = capsys.readouterr().out
    assert "Transfer pairs:" in out
    assert "Rule matches:" not in out
    assert "Wrote 1 transaction(s); backup at" in out

    pair_txn = next(
        t for t in load_existing_transactions(book_path) if t.description == "TRANSFER SPECIAL"
    )
    guids = {split.account_guid for split in pair_txn.splits}
    assert pb.SPARE_GUID not in guids


# --- --skip-unreconciled-accounts: import per account instead of all-or-nothing -----------


def _seed_phantom_bills_transaction(book_path: Path) -> None:
    """Write one extra, undetectable-as-duplicate transaction into Bills inside the window.

    Simulates a book that already holds an extra entry for this account/period that the
    export knows nothing about (the real-world case this flag targets): its amount, date and
    narrative never match any row in `_skip_accounts_export`'s CSV, so duplicate detection
    always classifies the CSV's own Bills rows as NEW. Because it is dated inside (not
    before) the export window, it inflates Bills' `closing_book` without touching
    `opening_book`, so it shows up as an *introduced* mismatch (FR-011) exactly like the
    unrelated, pre-existing duplicate entries found in the real investigation this feature
    followed from, rather than a mere balance-column typo the parser would reject outright.
    """
    accounts = load_book_accounts(book_path)
    bills = accounts.by_guid[pb.BILLS_GUID]
    phantom = ImportedTransaction(
        account=bills,
        last4=None,
        date=date(2026, 11, 2),
        amount=Decimal("99.00"),
        narrative="Phantom pre-existing entry",
        bank_category=None,
        bank_id=None,
        balance_after=None,
        format_name="debit-credit-balance",
        source_file=Path("seed.csv"),
        source_line=1,
    )
    apply_import(book_path, rows=(phantom,))


def _skip_accounts_export(tmp_path: Path) -> Path:
    """Everyday reconciles cleanly; Bills does not, once `_seed_phantom_bills_transaction` runs.

    Everyday: existing opening 100.00 (the fixture book's "Opening balance" split); one row
    credits 50.00 with a balance column consistent with that opening (150.00), so it
    reconciles (AGREE).

    Bills: existing opening 0.00 (no prior transactions). Both rows' balances are internally
    consistent with a 0.00 opening and the rows' own amounts (the parser rejects a file whose
    declared balances don't follow from its own amounts), so Bills reconciles too *unless*
    `_seed_phantom_bills_transaction` has added its extra entry first.
    """
    export = tmp_path / "skip-accounts.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},05/11/2026,SALARY ACME PTY,,50.00,150.00,,\n"
        + f"{pb.BILLS_NUMBER},10/11/2026,BILL PAYMENT,10.00,,40.00,,\n"
        + f"{pb.BILLS_NUMBER},01/11/2026,TRANSFER IN,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    return export


def test_without_the_flag_one_mismatched_account_still_blocks_the_whole_apply(
    book_path: Path, tmp_path: Path
) -> None:
    export = _skip_accounts_export(tmp_path)
    _seed_phantom_bills_transaction(book_path)
    before = book_path.read_bytes()
    assert main(["import", str(export), "--book", str(book_path), "--apply"]) == 4
    assert book_path.read_bytes() == before  # nothing written, not even Everyday's clean row


def test_main_rejects_unknown_skip_accounts_spelling() -> None:
    with pytest.raises(SystemExit) as exc:
        main(["import", "x.csv", "--book", "b.gnucash", "--skip-reconciled-accounts"])
    assert exc.value.code == 2


def test_preview_with_the_flag_reports_the_skipped_account_and_returns_zero(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _skip_accounts_export(tmp_path)
    _seed_phantom_bills_transaction(book_path)
    assert (
        main(["import", str(export), "--book", str(book_path), "--skip-unreconciled-accounts"]) == 0
    )
    out = capsys.readouterr().out
    assert "Assets:Bank:Everyday: AGREE" in out
    assert "Assets:Bank:Bills: MISMATCH" in out
    assert "Skipping" in out
    assert "Assets:Bank:Bills" in out.split("Skipping", 1)[1]


def test_apply_with_the_flag_writes_only_the_reconciling_account(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = _skip_accounts_export(tmp_path)
    _seed_phantom_bills_transaction(book_path)
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--skip-unreconciled-accounts",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Wrote 1 transaction(s); backup at" in out

    descriptions = {t.description for t in load_existing_transactions(book_path)}
    assert "SALARY ACME PTY" in descriptions  # Everyday's clean row was written
    assert "TRANSFER IN" not in descriptions  # Bills' rows were skipped, not written
    assert "BILL PAYMENT" not in descriptions


def test_apply_with_the_flag_and_every_account_mismatched_writes_nothing_but_still_succeeds(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    export = tmp_path / "bills-only.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.BILLS_NUMBER},10/11/2026,BILL PAYMENT,10.00,,40.00,,\n"
        + f"{pb.BILLS_NUMBER},01/11/2026,TRANSFER IN,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    _seed_phantom_bills_transaction(book_path)
    before = book_path.read_bytes()
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--skip-unreconciled-accounts",
            ]
        )
        == 0
    )
    assert book_path.read_bytes() == before  # every mapped account was skipped
    assert "Wrote 0 transaction(s)" in capsys.readouterr().out


def test_skip_flag_has_no_observable_effect_when_nothing_mismatches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Acceptance Scenario 1: with every mapped account reconciling, the flag changes nothing."""
    export = tmp_path / "skip-no-op.csv"
    export.write_text(
        "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"
        f"{pb.HOME_LOAN_NUMBER},10/11/2026,Payment,50.00,,-50.00,,\n",
        encoding="utf-8",
    )

    from fixtures.parser_book import write_book

    book_without_flag = write_book(tmp_path / "book-without-skip.gnucash", gzip=True)
    rc_without_flag = main(["import", str(export), "--book", str(book_without_flag), "--apply"])
    out_without_flag = capsys.readouterr().out

    book_with_flag = write_book(tmp_path / "book-with-skip.gnucash", gzip=True)
    rc_with_flag = main(
        [
            "import",
            str(export),
            "--book",
            str(book_with_flag),
            "--apply",
            "--skip-unreconciled-accounts",
        ]
    )
    out_with_flag = capsys.readouterr().out

    assert rc_without_flag == rc_with_flag == 0

    def _strip_backup_path(out: str) -> str:
        return out.split("backup at")[0]

    assert _strip_backup_path(out_without_flag) == _strip_backup_path(out_with_flag)


def test_skip_excludes_the_amount_mismatch_correction_too(
    fixtures_dir: Path, book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Edge case: with --allow-imbalance-adjustment also given, a skipped account's own

    AMOUNT_MISMATCH correction is excluded along with the rest of its rows, not applied —
    the account is seeded with an extra, unrelated entry the correction cannot fix, so it
    stays blocked (and thus skipped) even after the correction delta is accounted for.
    """
    export = fixtures_dir / "parser-amount-mismatch.csv"
    everyday = load_book_accounts(book_path).by_guid[pb.EVERYDAY_GUID]
    phantom = ImportedTransaction(
        account=everyday,
        last4=None,
        date=date(2026, 11, 1),
        amount=Decimal("10.00"),
        narrative="Phantom addition",
        bank_category=None,
        bank_id=None,
        balance_after=None,
        format_name="debit-credit-balance",
        source_file=Path("seed.csv"),
        source_line=1,
    )
    apply_import(book_path, rows=(phantom,))

    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--allow-imbalance-adjustment",
                "--skip-unreconciled-accounts",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Skipping" in out
    assert "Assets:Bank:Everyday" in out.split("Skipping", 1)[1]

    opening_transactions = [
        transaction
        for transaction in load_existing_transactions(book_path)
        if transaction.description == "Opening balance"
    ]
    assert len(opening_transactions) == 1
    (opening_split,) = [
        split for split in opening_transactions[0].splits if split.account_guid == everyday.guid
    ]
    assert opening_split.amount == Decimal("100.00")  # correction excluded, never applied


def test_skip_excludes_a_transfer_pair_spanning_a_skipped_and_a_clean_account(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Edge case: a transfer pair with one leg in a skipped account withholds both legs,

    even though the other leg's own account never introduces a mismatch by itself."""
    export = tmp_path / "skip-pair.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},02/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},10/11/2026,BILL PAYMENT,10.00,,40.00,,\n"
        + f"{pb.BILLS_NUMBER},01/11/2026,TRANSFER IN,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    _seed_phantom_bills_transaction(book_path)
    before = book_path.read_bytes()
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--skip-unreconciled-accounts",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Skipping" in out
    skipping_section = out.split("Skipping", 1)[1]
    assert "Assets:Bank:Bills" in skipping_section
    assert "Assets:Bank:Everyday" not in skipping_section
    assert "Wrote 0 transaction(s)" in out
    assert book_path.read_bytes() == before  # the pair's clean Everyday leg is withheld too


def test_skip_detects_a_genuine_new_mismatch_in_an_account_that_also_withheld_a_pair_leg(
    book_path: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The post-write check is account-aware, not account-blind: withholding one leg of a

    transfer pair for Everyday must not excuse a genuinely new, unrelated mismatch from
    something else Everyday wrote this run (an uncorrupted run here would pass; the
    monkeypatch simulates the one thing this check exists to catch — a write going wrong)."""
    export = tmp_path / "skip-pair-plus-unrelated.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},05/11/2026,Unrelated Purchase,20.00,,30.00,,\n"
        + f"{pb.EVERYDAY_NUMBER},02/11/2026,Transfer to Bills,50.00,,50.00,,\n"
        + f"{pb.BILLS_NUMBER},10/11/2026,BILL PAYMENT,10.00,,40.00,,\n"
        + f"{pb.BILLS_NUMBER},01/11/2026,TRANSFER IN,,50.00,50.00,,\n",
        encoding="utf-8",
    )
    _seed_phantom_bills_transaction(book_path)

    real_reconcile_all = cli_module._reconcile_all
    reconcile_calls = 0

    def corrupt_everyday_after_write(
        summaries: Sequence[AccountSummary],
        existing: Sequence[ExistingTransaction],
        to_write: Sequence[ImportedTransaction],
    ) -> list[ReconciliationResult]:
        nonlocal reconcile_calls
        reconcile_calls += 1
        results = real_reconcile_all(summaries, existing, to_write)
        if reconcile_calls == 1:
            return results
        return [
            replace(
                result,
                status=ReconciliationStatus.MISMATCH,
                difference=(result.difference or Decimal("0")) + Decimal("1.00"),
                introduced_difference=(result.introduced_difference or Decimal("0"))
                + Decimal("1.00"),
            )
            if result.account.full_name == "Assets:Bank:Everyday"
            else result
            for result in results
        ]

    monkeypatch.setattr(cli_module, "_reconcile_all", corrupt_everyday_after_write)

    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--skip-unreconciled-accounts",
            ]
        )
        == 4
    )
    err = capsys.readouterr().err
    assert "post-write reconciliation mismatch" in err


def test_skip_excludes_an_accepted_possible_duplicate_too(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Edge case: accepting a possible duplicate for a skipped account's row has no effect;

    it is withheld exactly like the rest of that account's rows. Accepting it is what makes
    the account's rows introduce a mismatch in the first place (it would double the phantom
    entry it duplicates), so the skip only takes effect because the acceptance was offered.
    """
    export = tmp_path / "skip-accept.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER + f"{pb.BILLS_NUMBER},02/11/2026,Possible dup test,,99.00,99.00,,\n",
        encoding="utf-8",
    )
    _seed_phantom_bills_transaction(book_path)
    before = book_path.read_bytes()
    assert (
        main(
            [
                "import",
                str(export),
                "--book",
                str(book_path),
                "--apply",
                "--skip-unreconciled-accounts",
                "--accept-possible-duplicate",
                f"{export}:2",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "Skipping" in out
    assert "Assets:Bank:Bills" in out.split("Skipping", 1)[1]
    assert "Wrote 0 transaction(s)" in out
    assert book_path.read_bytes() == before  # the accepted duplicate was withheld too


# --- suggest-rules: issue #5, suggesting rules from the book's own Bayesian data ----------


def test_suggest_rules_writes_only_the_clean_unambiguous_tokens(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`COFFEE` and `GROCER` both survive cleanup (both corroborated by
    `_BAYES_HISTORY_TRANSACTION`), unambiguously pointing at `Assets:Bank:Spare`."""
    out = tmp_path / "suggested.toml"
    before = book_path.read_bytes()

    assert main(["suggest-rules", "--book", str(book_path), "--out", str(out)]) == 0

    assert book_path.read_bytes() == before  # the book is never touched
    assert "Wrote 2 suggested rule(s)" in capsys.readouterr().out
    text = out.read_text(encoding="utf-8")
    assert 'pattern = "COFFEE"' in text
    assert 'pattern = "GROCER"' in text
    assert text.count('account = "Assets:Bank:Spare"') == 2
    assert "SHARED" not in text  # ambiguous between two accounts


def test_suggest_rules_skips_tokens_an_existing_rules_file_already_covers(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "suggested.toml"
    existing = tmp_path / "existing.toml"
    existing.write_text(
        '[[rule]]\npattern = "COFFEE"\naccount = "Assets:Bank:Bills"\n'
        '[[rule]]\npattern = "GROCER"\naccount = "Assets:Bank:Bills"\n',
        encoding="utf-8",
    )

    assert (
        main(
            [
                "suggest-rules",
                "--book",
                str(book_path),
                "--out",
                str(out),
                "--rules",
                str(existing),
            ]
        )
        == 0
    )

    assert "No unambiguous categorisation rules could be suggested" in capsys.readouterr().out
    assert out.read_text(encoding="utf-8").count("[[rule]]") == 0


def test_suggest_rules_refuses_to_overwrite_an_existing_out_file_without_force(
    book_path: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "suggested.toml"
    out.write_text("# hand-written rules, do not clobber\n", encoding="utf-8")

    assert main(["suggest-rules", "--book", str(book_path), "--out", str(out)]) == 2

    assert "hand-written rules" in out.read_text(encoding="utf-8")
    assert "already exists" in capsys.readouterr().err


def test_suggest_rules_force_overwrites_an_existing_out_file(
    book_path: Path, tmp_path: Path
) -> None:
    out = tmp_path / "suggested.toml"
    out.write_text("# stale\n", encoding="utf-8")

    assert main(["suggest-rules", "--book", str(book_path), "--out", str(out), "--force"]) == 0

    assert "COFFEE" in out.read_text(encoding="utf-8")


def test_suggest_rules_book_path_that_does_not_exist_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    missing = tmp_path / "nope.gnucash"
    out = tmp_path / "suggested.toml"

    assert main(["suggest-rules", "--book", str(missing), "--out", str(out)]) == 2

    assert not out.exists()
    assert f"cannot open book {missing}" in capsys.readouterr().err


# --- -h documents every option, not just every option's name ------------------------------


@pytest.mark.parametrize(
    "command", ["read", "import", "reconcile", "suggest-rules", "bayes-accuracy"]
)
def test_subcommand_help_describes_every_option(command: str) -> None:
    """`--book`, `--formats`, `--format` and `--account` had no help text on `import` and

    `reconcile` (only `read` documented them): argparse still listed the option names in
    `-h`, but gave no indication of what any of them did.
    """
    subparsers = next(
        action
        for action in cli_module.build_parser()._actions
        if isinstance(action, argparse._SubParsersAction)
    )
    for action in subparsers.choices[command]._actions:
        if action.dest == "help":
            continue
        assert action.help, f"{command} -h: {action.option_strings or action.dest} has no help"


# --- Bayesian second-tier categorisation (specs/006-bayes-token-classifier) ----------------


BAYES_DINING_GUID = "000000000000000000000000000bee1"
BAYES_DINING_NAME = "Dining"
_BAYES_HISTORY_TRANSACTION = f"""<gnc:transaction version="2.0.0">
  <trn:id type="guid">000000000000000000000000000bee2</trn:id>
  <trn:currency>
    <cmdty:space>CURRENCY</cmdty:space>
    <cmdty:id>AUD</cmdty:id>
  </trn:currency>
  <trn:date-posted>
    <ts:date>2026-11-02 10:00:00 +0000</ts:date>
  </trn:date-posted>
  <trn:date-entered>
    <ts:date>2026-11-02 10:00:00 +0000</ts:date>
  </trn:date-entered>
  <trn:description>COFFEE GROCER run</trn:description>
  <trn:splits>
    <trn:split>
      <split:id type="guid">000000000000000000000000000bee3</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>-500/100</split:value>
      <split:quantity>-500/100</split:quantity>
      <split:account type="guid">{pb.EVERYDAY_GUID}</split:account>
    </trn:split>
    <trn:split>
      <split:id type="guid">000000000000000000000000000bee4</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>500/100</split:value>
      <split:quantity>500/100</split:quantity>
      <split:account type="guid">{BAYES_DINING_GUID}</split:account>
    </trn:split>
  </trn:splits>
</gnc:transaction>
"""


def _book_with_bayes_history(tmp_path: Path, name: str = "bayes-book.gnucash") -> Path:
    """A copy of the synthetic book with a real (non-BANK) Expenses-like Dining account, and
    a second, already-categorised history transaction whose description carries two tokens
    (COFFEE, GROCER) agreeing on it — satisfying the margin's MIN_DISTINCT_TOKENS requirement
    and recent enough (2026-11-02) not to be stale. `bayes_accuracy._actual_account_guid`
    only treats a non-BANK/CREDIT counter split as the real categorisation target, so the
    target here must not itself be a BANK account the way the fixture's other accounts
    (e.g. Assets:Bank:Spare) are; the original "Opening balance" transaction (posted to
    Imbalance) is left untouched so it stays "not_comparable" rather than a false "wrong"."""
    custom_bayes = pb._bayes_map(
        {"COFFEE": {BAYES_DINING_GUID: 5}, "GROCER": {BAYES_DINING_GUID: 5}}
    )
    dining_account = pb._account("Dining", BAYES_DINING_GUID, "EXPENSE", pb.ROOT_GUID)
    xml = pb.book_xml().replace(pb._BAYES_MAP, custom_bayes)
    # Drop the shared fixture's own COFFEE/GROCER history transaction (it agrees with
    # Assets:Bank:Spare, irrelevant and noisy for this self-contained Dining scenario) and
    # restore the single pre-existing-transaction count this custom book builds on top of.
    xml = xml.replace(pb._BAYES_HISTORY_TRANSACTION, "").replace(
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">1</gnc:count-data>',
    )
    xml = xml.replace(
        pb._TRANSACTION, dining_account + pb._TRANSACTION + _BAYES_HISTORY_TRANSACTION
    )
    path = tmp_path / name
    path.write_bytes(xml.encode("utf-8"))
    return path


def test_import_preview_shows_a_bayesian_match_separately_from_rule_matches(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    book = _book_with_bayes_history(tmp_path)
    export = tmp_path / "coffee.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,COFFEE GROCER purchase,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book)])
    out = capsys.readouterr().out
    assert "Bayes matches" in out
    assert f"-> {BAYES_DINING_NAME}" in out
    assert "Uncategorised (no rule, no transfer pair): 0" in out
    assert "Rule matches:" not in out


def test_import_apply_routes_a_bayesian_match_to_its_account(tmp_path: Path) -> None:
    book = _book_with_bayes_history(tmp_path)
    export = tmp_path / "coffee.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,COFFEE GROCER purchase,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    assert main(["import", str(export), "--book", str(book), "--apply"]) == 0
    txn = next(
        t for t in load_existing_transactions(book) if t.description == "COFFEE GROCER purchase"
    )
    assert any(split.account_guid == BAYES_DINING_GUID for split in txn.splits)


def test_import_no_bayes_categorisation_falls_back_to_imbalance(tmp_path: Path) -> None:
    book = _book_with_bayes_history(tmp_path)
    export = tmp_path / "coffee.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,COFFEE GROCER purchase,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    assert (
        main(["import", str(export), "--book", str(book), "--apply", "--no-bayes-categorisation"])
        == 0
    )
    txn = next(
        t for t in load_existing_transactions(book) if t.description == "COFFEE GROCER purchase"
    )
    assert any(split.account_guid == pb.IMBALANCE_GUID for split in txn.splits)


def test_import_a_rule_match_takes_priority_over_a_bayesian_match(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    book = _book_with_bayes_history(tmp_path)
    export = tmp_path / "coffee.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,COFFEE GROCER purchase,24.50,,75.50,,\n",
        encoding="utf-8",
    )
    rules = tmp_path / "rules.toml"
    rules.write_text(
        '[[rule]]\npattern = "COFFEE GROCER"\naccount = "Assets:Bank:Bills"\n', encoding="utf-8"
    )
    main(["import", str(export), "--book", str(book), "--rules", str(rules)])
    out = capsys.readouterr().out
    assert "Rule matches:" in out
    assert "Bayes matches" not in out


# --- bayes-accuracy ------------------------------------------------------------------------


def test_bayes_accuracy_reports_too_little_history_for_a_small_book(
    book_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["bayes-accuracy", "--book", str(book_path)]) == 0
    out = capsys.readouterr().out
    assert "Evaluated:    2 transaction(s)" in out
    assert "Too few already-categorised transactions" in out


def test_bayes_accuracy_breaks_down_wrong_outcomes_by_actual_account() -> None:
    """US3/AC2: the report must be specific enough to show which accounts this method is
    least trustworthy for, not just an aggregate wrong count (data-model.md "Retrospective
    accuracy report... breakdown of where it disagreed")."""
    groceries = BookAccount(
        guid="g-groceries",
        full_name="Expenses:Groceries",
        account_type="EXPENSE",
        code=None,
        placeholder=False,
    )
    dining = BookAccount(
        guid="g-dining",
        full_name="Expenses:Dining",
        account_type="EXPENSE",
        code=None,
        placeholder=False,
    )
    spare = BookAccount(
        guid="g-spare",
        full_name="Assets:Bank:Spare",
        account_type="BANK",
        code=None,
        placeholder=False,
    )
    accounts = BookAccounts(
        by_guid={a.guid: a for a in (groceries, dining, spare)}, csv_account_map={}
    )

    def _txn(guid: str) -> ExistingTransaction:
        return ExistingTransaction(guid=guid, date=date(2026, 11, 1), description="x", splits=())

    def _wrong(guid: str, actual_guid: str) -> RetrospectiveOutcome:
        return RetrospectiveOutcome(
            transaction=_txn(guid),
            actual_account_guid=actual_guid,
            proposed=BayesMatch(target_account=spare, score=10, runner_up_score=0),
            outcome="wrong",
        )

    outcomes = (
        _wrong("t1", "g-groceries"),
        _wrong("t2", "g-groceries"),
        _wrong("t3", "g-dining"),
    )
    report = RetrospectiveReport(
        outcomes=outcomes,
        evaluated_count=3,
        attempted_count=3,
        correct_count=0,
        wrong_count=3,
        declined_count=0,
        not_comparable_count=0,
        too_little_history=True,
    )
    out = io.StringIO()

    cli_module._print_bayes_accuracy(report, accounts, out)

    text = out.getvalue()
    assert "Wrong by account (most often wrong first):" in text
    assert "Expenses:Groceries: 2" in text
    assert "Expenses:Dining: 1" in text
    assert text.index("Expenses:Groceries: 2") < text.index("Expenses:Dining: 1")


def test_bayes_accuracy_bad_book_path_is_a_usage_error(tmp_path: Path) -> None:
    missing = tmp_path / "nope.gnucash"
    assert main(["bayes-accuracy", "--book", str(missing)]) == 2


def test_bayes_accuracy_never_writes_to_the_book(book_path: Path) -> None:
    before = book_path.read_bytes()
    main(["bayes-accuracy", "--book", str(book_path)])
    assert book_path.read_bytes() == before


def test_sc005_bayes_categorisation_reduces_uncategorised_rows_without_wrong_guesses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC-005 end to end: the same export run twice, with and without the method, leaves
    fewer rows uncategorised when it is enabled, and `bayes-accuracy` against the resulting
    book reports zero wrong guesses for what it did categorise."""
    with_bayes_book = _book_with_bayes_history(tmp_path, "with-bayes.gnucash")
    without_bayes_book = _book_with_bayes_history(tmp_path, "without-bayes.gnucash")
    export = tmp_path / "coffee.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,COFFEE GROCER purchase,24.50,,75.50,,\n",
        encoding="utf-8",
    )

    main(["import", str(export), "--book", str(with_bayes_book), "--apply"])
    with_bayes_out = capsys.readouterr().out
    main(
        [
            "import",
            str(export),
            "--book",
            str(without_bayes_book),
            "--apply",
            "--no-bayes-categorisation",
        ]
    )
    without_bayes_out = capsys.readouterr().out

    assert "Uncategorised (no rule, no transfer pair): 0" in with_bayes_out
    assert "Uncategorised (no rule, no transfer pair): 1" in without_bayes_out

    main(["bayes-accuracy", "--book", str(with_bayes_book)])
    accuracy_out = capsys.readouterr().out
    assert "Wrong:      0 (0/2 of attempted)" in accuracy_out
    assert "Evaluated:    3 transaction(s)" in accuracy_out


def test_import_dry_run_never_auto_categorises_several_tied_score_rows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """SC-002 end to end (`/speckit-analyze` finding F5): a fixture whose only surviving
    tokens are tied 1-for-1 across two accounts must never auto-categorise, for several rows
    at once, not just as a single `classify()` unit check."""
    custom_bayes = pb._bayes_map(
        {
            "TIEDWORD": {pb.SPARE_GUID: 5, pb.BILLS_GUID: 5},
            "ALSOTIED": {pb.SPARE_GUID: 3, pb.BILLS_GUID: 3},
        }
    )
    xml = pb.book_xml().replace(pb._BAYES_MAP, custom_bayes)
    xml = xml.replace(
        "<trn:description>Opening balance</trn:description>",
        "<trn:description>Opening balance TIEDWORD ALSOTIED</trn:description>",
    )
    book = tmp_path / "tied.gnucash"
    book.write_bytes(xml.encode("utf-8"))
    export = tmp_path / "tied.csv"
    export.write_text(
        _TRANSFER_PAIR_HEADER
        + f"{pb.EVERYDAY_NUMBER},13/11/2026,ALSOTIED purchase,15.00,,75.00,,\n"
        + f"{pb.EVERYDAY_NUMBER},12/11/2026,TIEDWORD purchase,10.00,,90.00,,\n",
        encoding="utf-8",
    )
    main(["import", str(export), "--book", str(book)])
    out = capsys.readouterr().out
    assert "Bayes matches" not in out
    assert "Uncategorised (no rule, no transfer pair): 2" in out


def test_bayes_accuracy_rejects_apply(tmp_path: Path) -> None:
    missing = tmp_path / "ignored.gnucash"
    with pytest.raises(SystemExit) as exc:
        main(["bayes-accuracy", "--book", str(missing), "--apply"])
    assert exc.value.code == 2
