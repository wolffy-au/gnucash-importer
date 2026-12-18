from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gnucash_importer.parsers.csv_export import ExportRow, read_export, read_header
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry

HEADER = "Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial\n"


@pytest.fixture
def fmt() -> ExportFormat:
    (default,) = FormatRegistry.load(None).formats
    return default


def _write(tmp_path: Path, text: str, name: str = "export.csv") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _one_row(tmp_path: Path, fmt: ExportFormat, row: str) -> ExportRow:
    parsed = read_export(_write(tmp_path, HEADER + row + "\n"), fmt)
    assert parsed.problems == ()
    (only,) = parsed.rows
    return only


def test_all_accounts_fixture_reads_every_row(fixtures_dir: Path, fmt: ExportFormat) -> None:
    parsed = read_export(fixtures_dir / "parser-all-accounts.csv", fmt)
    assert parsed.problems == ()
    assert len(parsed.rows) == 9
    assert [row.line for row in parsed.rows] == list(range(2, 11))
    assert parsed.file == fixtures_dir / "parser-all-accounts.csv"


def test_a_debit_is_negative_and_a_credit_positive(tmp_path: Path, fmt: ExportFormat) -> None:
    debit = _one_row(tmp_path, fmt, "000111222333,05/11/2026,A,12.50,,100.00,POS,")
    assert debit.amount == Decimal("-12.50")
    credit = _one_row(tmp_path, fmt, "000111222333,05/11/2026,A,,12.50,100.00,DEP,")
    assert credit.amount == Decimal("12.50")


def test_the_date_is_parsed_with_the_formats_pattern(tmp_path: Path, fmt: ExportFormat) -> None:
    row = _one_row(tmp_path, fmt, "000111222333,03/11/2026,A,1.00,,1.00,,")
    assert row.date == date(2026, 11, 3)  # day first, not month first


def test_amounts_and_balances_are_exact_decimals(tmp_path: Path, fmt: ExportFormat) -> None:
    row = _one_row(tmp_path, fmt, '000111222333,05/11/2026,A,"1,234.56",,"-12,345.10",,')
    assert row.amount == Decimal("-1234.56")
    assert row.balance == Decimal("-12345.10")
    assert isinstance(row.amount, Decimal) and isinstance(row.balance, Decimal)
    assert str(row.balance) == "-12345.10"  # scale kept as written


def test_the_narrative_is_kept_exactly(fixtures_dir: Path, fmt: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    narratives = [row.narrative for row in rows]
    assert narratives[0] == 'CAFE, "THE CORNER"'
    assert narratives[2] == "POWER CO   "


def test_empty_category_and_bank_id_become_none(fixtures_dir: Path, fmt: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    assert rows[3].category is None and rows[3].bank_id is None
    assert rows[2].category == "PAYMENT" and rows[2].bank_id == "000123"


def test_the_account_value_is_read(fixtures_dir: Path, fmt: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    assert rows[0].account_value == "000111222333"


def test_a_byte_order_mark_is_tolerated(tmp_path: Path, fmt: ExportFormat) -> None:
    path = tmp_path / "bom.csv"
    path.write_bytes(
        b"\xef\xbb\xbf" + (HEADER + "000111222333,05/11/2026,A,1.00,,1.00,,\n").encode()
    )
    assert read_header(path)[0] == "Bank Account"
    assert len(read_export(path, fmt).rows) == 1


def test_blank_lines_are_skipped_and_line_numbers_kept(tmp_path: Path, fmt: ExportFormat) -> None:
    text = HEADER + "\n000111222333,05/11/2026,A,1.00,,1.00,,\n\n,,,,,,,\n"
    parsed = read_export(_write(tmp_path, text), fmt)
    assert [row.line for row in parsed.rows] == [3]
    assert parsed.problems == ()


def test_columns_are_found_by_name_and_extra_columns_ignored(
    tmp_path: Path, fmt: ExportFormat
) -> None:
    text = (
        "Serial,Extra,Balance,Credit Amount,Debit Amount,Narrative,Date,Categories,Bank Account\n"
        "77,ignored,10.00,,2.00,Shop,05/11/2026,POS,000111222333\n"
    )
    (row,) = read_export(_write(tmp_path, text), fmt).rows
    assert row.amount == Decimal("-2.00")
    assert row.narrative == "Shop"
    assert row.bank_id == "77"
    assert row.account_value == "000111222333"


def test_a_row_is_numbered_by_the_line_it_starts_on(tmp_path: Path, fmt: ExportFormat) -> None:
    text = (
        HEADER
        + '000111222333,05/11/2026,"TWO\nLINES",1.00,,1.00,,\n'
        + "000111222333,04/11/2026,B,1.00,,2.00,,\n"
    )
    rows = read_export(_write(tmp_path, text), fmt).rows
    assert [row.line for row in rows] == [2, 4]
    assert rows[0].narrative == "TWO\nLINES"


def test_read_header_trims_cells(tmp_path: Path) -> None:
    assert read_header(_write(tmp_path, " Date , Narrative \n")) == ("Date", "Narrative")
