import hashlib
import logging
from pathlib import Path

import pytest

from fixtures import parser_book as pb
from gnucash_importer.cli import main
from gnucash_importer.parsers.formats import DEFAULT_FORMATS_RESOURCE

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
    assert err[0].startswith(files[0]) and err[1].startswith(files[1])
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
