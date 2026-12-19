import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gnucash_importer.errors import DataError
from gnucash_importer.parsers.csv_export import ExportRow, read_export, read_header
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry, MoneyOut, SignedAmount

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
    assert isinstance(row.amount, Decimal)
    assert isinstance(row.balance, Decimal)
    assert str(row.balance) == "-12345.10"  # scale kept as written


def test_the_narrative_is_kept_exactly(fixtures_dir: Path, fmt: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    narratives = [row.narrative for row in rows]
    assert narratives[0] == 'CAFE, "THE CORNER"'
    assert narratives[2] == "POWER CO   "


def test_empty_category_and_bank_id_become_none(fixtures_dir: Path, fmt: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-all-accounts.csv", fmt).rows
    assert rows[3].category is None
    assert rows[3].bank_id is None
    assert rows[2].category == "PAYMENT"
    assert rows[2].bank_id == "000123"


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


# --- User story 2: row problems ---------------------------------------------------------


def _problems(path: Path, fmt: ExportFormat) -> list[str]:
    return [problem.render() for problem in read_export(path, fmt).problems]


def test_bad_dates_are_all_reported(fixtures_dir: Path, fmt: ExportFormat) -> None:
    path = fixtures_dir / "parser-defect-bad-date.csv"
    parsed = read_export(path, fmt)
    assert [(p.line, p.field) for p in parsed.problems] == [(2, "Date"), (3, "Date")]
    assert parsed.problems[0].message == (
        '"31/02/2026" is not a valid date for format debit-credit-balance (%d/%m/%Y)'
    )
    assert parsed.problems[0].file == path
    assert [row.line for row in parsed.rows] == [4]


def test_non_numeric_amount_and_balance_are_reported(fixtures_dir: Path, fmt: ExportFormat) -> None:
    parsed = read_export(fixtures_dir / "parser-defect-bad-amount.csv", fmt)
    assert [(p.line, p.field, p.message) for p in parsed.problems] == [
        (2, "Debit Amount", '"$4.50" is not a number'),
        (3, "Balance", '"1O0.00" is not a number'),
    ]
    assert parsed.rows == ()


@pytest.mark.parametrize(
    "text",
    ["1e5", "NaN", "Infinity", "+5", "1 2", "(5.00)", "1,2,3", "1.2.3", "-", ".", "١٢"],
)
def test_only_plain_decimal_numbers_are_amounts(
    tmp_path: Path, fmt: ExportFormat, text: str
) -> None:
    path = _write(tmp_path, HEADER + f'000111222333,05/11/2026,A,"{text}",,1.00,,\n')
    (problem,) = read_export(path, fmt).problems
    assert problem.field == "Debit Amount"


def test_a_row_with_two_bad_fields_reports_both(tmp_path: Path, fmt: ExportFormat) -> None:
    path = _write(tmp_path, HEADER + "000111222333,99/99/2026,A,x,,y,,\n")
    fields = [p.field for p in read_export(path, fmt).problems]
    assert fields == ["Date", "Debit Amount", "Balance"]


def test_both_amounts_set_is_a_problem(fixtures_dir: Path, fmt: ExportFormat) -> None:
    assert _problems(fixtures_dir / "parser-defect-both-amounts.csv", fmt) == [
        f"{fixtures_dir / 'parser-defect-both-amounts.csv'}:2: Debit Amount/Credit Amount: "
        "both are set; exactly one must be"
    ]


def test_neither_amount_set_is_a_problem(fixtures_dir: Path, fmt: ExportFormat) -> None:
    (problem,) = read_export(fixtures_dir / "parser-defect-no-amount.csv", fmt).problems
    assert (problem.line, problem.field) == (2, "Debit Amount/Credit Amount")
    assert problem.message == "neither is set; exactly one must be"


def test_a_file_that_is_not_utf8_is_one_problem(fixtures_dir: Path, fmt: ExportFormat) -> None:
    path = fixtures_dir / "parser-defect-not-utf8.csv"
    parsed = read_export(path, fmt)
    (problem,) = parsed.problems
    assert problem.file == path
    assert problem.line is None
    assert "not valid UTF-8" in problem.message
    assert parsed.rows == ()
    with pytest.raises(DataError) as caught:
        read_header(path)
    assert caught.value.problems == parsed.problems


def test_a_zero_byte_file_has_no_header(fixtures_dir: Path, fmt: ExportFormat) -> None:
    path = fixtures_dir / "parser-defect-empty.csv"
    assert read_header(path) == ()
    (problem,) = read_export(path, fmt).problems
    assert problem.file == path
    assert problem.message == "the file is empty; format not recognised"


def test_missing_required_columns_are_one_problem(tmp_path: Path, fmt: ExportFormat) -> None:
    path = _write(tmp_path, "Date,Narrative\n05/11/2026,A\n")
    parsed = read_export(path, fmt)
    (problem,) = parsed.problems
    assert problem.message.startswith("missing columns for format debit-credit-balance: ")
    assert "Bank Account" in problem.message
    assert parsed.rows == ()


# --- User story 4: the signed amount style and absent columns ------------------------------


@pytest.fixture
def signed() -> ExportFormat:
    fmt = FormatRegistry.load(Path(__file__).parent / "fixtures" / "parser-test-formats.toml").get(
        "signed-no-account"
    )
    assert fmt is not None
    return fmt


def test_signed_money_out_negative_keeps_the_sign(fixtures_dir: Path, signed: ExportFormat) -> None:
    parsed = read_export(fixtures_dir / "parser-no-account-no-balance.csv", signed)
    assert parsed.problems == ()
    assert [row.amount for row in parsed.rows] == [
        Decimal("250.00"),
        Decimal("-42.10"),
        Decimal("1005.00"),
    ]
    assert parsed.rows[1].narrative == "GROCER, MAIN ST"
    assert parsed.rows[0].date == date(2026, 11, 1)


def test_signed_money_out_positive_flips_the_sign(tmp_path: Path, signed: ExportFormat) -> None:
    flipped = dataclasses.replace(
        signed, amount=SignedAmount(column="Amount", money_out=MoneyOut.POSITIVE)
    )
    path = _write(tmp_path, "Posted,Description,Amount,Type\n2026-11-01,SHOP,42.10,\n")
    (row,) = read_export(path, flipped).rows
    assert row.amount == Decimal("-42.10")


@pytest.mark.parametrize(
    ("row", "field"),
    [
        ("000111222333,05/11/2026,A,-12.50,,100.00,,", "Debit Amount"),
        ("000111222333,05/11/2026,A,,-12.50,100.00,,", "Credit Amount"),
    ],
)
def test_a_negative_debit_or_credit_is_a_problem(
    tmp_path: Path, fmt: ExportFormat, row: str, field: str
) -> None:
    parsed = read_export(_write(tmp_path, HEADER + row + "\n"), fmt)
    assert parsed.rows == ()
    (problem,) = parsed.problems
    assert (problem.field, problem.message) == (
        field,
        ('"-12.50" is negative; debit and credit amounts are written without a minus sign'),
    )


def test_an_empty_account_value_is_a_problem(tmp_path: Path, fmt: ExportFormat) -> None:
    parsed = read_export(_write(tmp_path, HEADER + " ,05/11/2026,A,1.00,,1.00,,\n"), fmt)
    assert parsed.rows == ()
    (problem,) = parsed.problems
    assert (problem.line, problem.field, problem.message) == (2, "Bank Account", "is empty")


def test_a_field_over_the_csv_size_limit_is_a_problem(tmp_path: Path, fmt: ExportFormat) -> None:
    long_row = "000111222333,05/11/2026," + "x" * 200_000 + ",1.00,,1.00,,"
    parsed = read_export(_write(tmp_path, HEADER + long_row + "\n"), fmt)
    (problem,) = parsed.problems
    assert problem.line == 2
    assert problem.message.startswith("not readable as CSV: field larger than field limit")


def test_a_header_over_the_csv_size_limit_is_a_data_error(tmp_path: Path) -> None:
    path = _write(tmp_path, "x" * 200_000 + "\n")
    with pytest.raises(DataError, match="not readable as CSV"):
        read_header(path)


def test_read_export_reports_a_header_over_the_csv_size_limit(
    tmp_path: Path, fmt: ExportFormat
) -> None:
    parsed = read_export(_write(tmp_path, "x" * 200_000 + "\n"), fmt)
    (problem,) = parsed.problems
    assert problem.line == 1
    assert problem.message.startswith("not readable as CSV: field larger than field limit")
    assert parsed.rows == ()


def test_no_account_or_balance_column_gives_none(fixtures_dir: Path, signed: ExportFormat) -> None:
    rows = read_export(fixtures_dir / "parser-no-account-no-balance.csv", signed).rows
    assert all(row.account_value is None and row.balance is None for row in rows)
    assert all(row.bank_id is None for row in rows)
    assert rows[2].category is None
    assert rows[0].category == "DEP"


def test_an_empty_signed_amount_is_a_problem(tmp_path: Path, signed: ExportFormat) -> None:
    path = _write(tmp_path, "Posted,Description,Amount,Type\n2026-11-01,SHOP,,\n")
    (problem,) = read_export(path, signed).problems
    assert (problem.field, problem.message) == ("Amount", "is empty")
