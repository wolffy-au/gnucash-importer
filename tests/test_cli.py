import hashlib
from pathlib import Path

import pytest

from gnucash_importer.cli import main
from gnucash_importer.parsers.formats import DEFAULT_FORMATS_RESOURCE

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
