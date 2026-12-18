from pathlib import Path

import pytest

from gnucash_importer.errors import DataError, FormatsFileError
from gnucash_importer.parsers.formats import (
    DebitCreditAmount,
    ExportFormat,
    FormatRegistry,
    MoneyOut,
    RowOrder,
    SignedAmount,
)

DEFAULT_HEADER = [
    "Bank Account",
    "Date",
    "Narrative",
    "Debit Amount",
    "Credit Amount",
    "Balance",
    "Categories",
    "Serial",
]


def _default() -> ExportFormat:
    registry = FormatRegistry.load(None)
    (fmt,) = registry.formats
    return fmt


def test_the_shipped_default_holds_exactly_debit_credit_balance() -> None:
    fmt = _default()
    assert fmt == ExportFormat(
        name="debit-credit-balance",
        date_column="Date",
        narrative_column="Narrative",
        date_format="%d/%m/%Y",
        amount=DebitCreditAmount(debit_column="Debit Amount", credit_column="Credit Amount"),
        row_order=RowOrder.NEWEST_FIRST,
        account_column="Bank Account",
        balance_column="Balance",
        category_column="Categories",
        bank_id_column="Serial",
    )


def test_the_default_registry_names_its_source() -> None:
    assert FormatRegistry.load(None).source == "formats.toml (shipped default)"


def test_required_columns_list_every_named_column() -> None:
    assert sorted(_default().required_columns) == sorted(DEFAULT_HEADER)


def test_a_header_with_extra_and_reordered_columns_matches() -> None:
    header = ["Extra", *reversed(DEFAULT_HEADER), "Another"]
    assert _default().matches(header)


def test_header_cells_are_trimmed_before_matching() -> None:
    assert _default().matches([f" {cell} " for cell in DEFAULT_HEADER])


def test_a_header_missing_one_column_does_not_match() -> None:
    header = [cell for cell in DEFAULT_HEADER if cell != "Serial"]
    fmt = _default()
    assert not fmt.matches(header)
    assert fmt.missing_columns(header) == ("Serial",)


def test_a_formats_file_given_by_path_is_loaded(tmp_path: Path) -> None:
    path = tmp_path / "mine.toml"
    path.write_text(
        """
[[format]]
name = "mine"
date_column = "When"
narrative_column = "What"
date_format = "%Y-%m-%d"
row_order = "oldest-first"

[format.amount]
style = "debit-credit"
debit_column = "Out"
credit_column = "In"
""",
        encoding="utf-8",
    )
    registry = FormatRegistry.load(path)
    assert registry.source == str(path)
    (fmt,) = registry.formats
    assert fmt.row_order is RowOrder.OLDEST_FIRST
    assert fmt.account_column is None and fmt.balance_column is None
    assert sorted(fmt.required_columns) == ["In", "Out", "What", "When"]


# --- User story 4: validating the formats file, recognising and naming formats -------------

TEST_FORMATS = Path(__file__).parent / "fixtures" / "parser-test-formats.toml"
INVALID = Path(__file__).parent / "fixtures"


def _load_error(path: Path) -> list[str]:
    with pytest.raises(FormatsFileError) as caught:
        FormatRegistry.load(path)
    return [problem.render() for problem in caught.value.problems]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "bad-toml",
            ": invalid TOML: Expected '=' after a key in a key/value pair (at line 2, column 6)",
        ),
        ("missing-setting", ': format "mine": narrative_column: is required'),
        ("unknown-key", ': format "mine": colour: unknown setting'),
        (
            "bad-date-pattern",
            ': format "mine": date_format: "%d/%m/%Y %H:%M" uses a time directive (%H); only '
            "date directives are allowed",
        ),
        (
            "unknown-amount-style",
            ': format "mine": amount.style: unknown value "single"; expected "debit-credit" or '
            '"signed"',
        ),
        ("duplicate-name", ': duplicate format name "mine"'),
        (
            "column-two-roles",
            ': format "mine": amount.credit_column: "Narrative" is already the '
            "narrative_column; one column may play only one role",
        ),
    ],
)
def test_an_invalid_formats_file_names_file_format_and_setting(name: str, expected: str) -> None:
    path = INVALID / f"parser-formats-invalid-{name}.toml"
    assert _load_error(path) == [f"{path}{expected}"]


def _write_formats(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "formats.toml"
    path.write_text(text, encoding="utf-8")
    return path


VALID = """
[[format]]
name = "mine"
date_column = "Date"
narrative_column = "Narrative"
date_format = "%d/%m/%Y"
row_order = "newest-first"

[format.amount]
style = "signed"
column = "Amount"
money_out = "negative"
"""


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        (
            'name = "mine"',
            'name = "My Bank"',
            'format "My Bank": name: must be lowercase letters, digits and hyphens',
        ),
        (
            'row_order = "newest-first"',
            'row_order = "sideways"',
            'format "mine": row_order: unknown value "sideways"; expected "newest-first" or '
            '"oldest-first"',
        ),
        (
            'money_out = "negative"',
            'money_out = "out"',
            'format "mine": amount.money_out: unknown value "out"; expected "negative" or '
            '"positive"',
        ),
        (
            'date_format = "%d/%m/%Y"',
            'date_format = "%d/%m"',
            'format "mine": date_format: "%d/%m" must contain a day, a month and a year',
        ),
        (
            'date_format = "%d/%m/%Y"',
            'date_format = "%d/%m/%Y %Q"',
            'format "mine": date_format: "%d/%m/%Y %Q" uses an unsupported directive (%Q); '
            "allowed: %d %m %Y %y %b %B",
        ),
        (
            'date_format = "%d/%m/%Y"',
            'date_format = "%d/%m/%Y %z"',
            'format "mine": date_format: "%d/%m/%Y %z" uses a time directive (%z); only date '
            "directives are allowed",
        ),
        ('date_column = "Date"', "date_column = 3", 'format "mine": date_column: must be text'),
        (
            'date_column = "Date"',
            'date_column = "  "',
            'format "mine": date_column: must not be empty',
        ),
        (
            'style = "signed"',
            'style = "debit-credit"',
            'format "mine": amount.debit_column: is required',
        ),
        ('column = "Amount"', 'colour = "Amount"', 'format "mine": amount.colour: unknown setting'),
        ('name = "mine"', "", "format 1: name: is required"),
        ('date_format = "%d/%m/%Y"', "", 'format "mine": date_format: is required'),
        ('row_order = "newest-first"', "", 'format "mine": row_order: is required'),
        ('style = "signed"', "", 'format "mine": amount.style: is required'),
    ],
)
def test_each_invalid_setting_is_reported(
    tmp_path: Path, old: str, new: str, expected: str
) -> None:
    path = _write_formats(tmp_path, VALID.replace(old, new))
    assert expected in [line.removeprefix(f"{path}: ") for line in _load_error(path)]


def test_every_problem_in_the_file_is_reported_at_once(tmp_path: Path) -> None:
    text = VALID.replace('row_order = "newest-first"', 'row_order = "x"\nzzz = 1')
    assert len(_load_error(_write_formats(tmp_path, text))) == 2


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("", "no formats defined"),
        ("format = 3", "format: must be a list of [[format]] tables"),
        ("other = 1\n" + VALID, "other: unknown setting"),
        (VALID.replace("[format.amount]", "[format.nope]"), 'format "mine": amount: is required'),
        (
            VALID.replace('[format.amount]\nstyle = "signed"', 'amount = "signed"\n[format.x]'),
            'format "mine": amount: must be a table',
        ),
    ],
)
def test_the_files_shape_is_checked(tmp_path: Path, text: str, expected: str) -> None:
    path = _write_formats(tmp_path, text)
    assert any(line.endswith(expected) for line in _load_error(path))


def test_a_formats_file_that_is_not_utf8_is_a_formats_file_error(tmp_path: Path) -> None:
    path = tmp_path / "formats.toml"
    path.write_bytes(b'name = "caf\xe9"\n')
    (line,) = _load_error(path)
    assert line.startswith(f"{path}: not valid UTF-8")


def test_the_test_formats_file_defines_two_formats() -> None:
    registry = FormatRegistry.load(TEST_FORMATS)
    assert registry.names == ("debit-credit-balance", "signed-no-account")
    signed = registry.get("signed-no-account")
    assert signed is not None
    assert signed.amount == SignedAmount(column="Amount", money_out=MoneyOut.NEGATIVE)
    assert signed.account_column is None and signed.balance_column is None
    assert sorted(signed.required_columns) == ["Amount", "Description", "Posted", "Type"]
    assert registry.get("nope") is None


def test_recognise_returns_the_one_matching_format() -> None:
    registry = FormatRegistry.load(TEST_FORMATS)
    assert registry.recognise(DEFAULT_HEADER, Path("a.csv")).name == "debit-credit-balance"
    header = ["Posted", "Description", "Amount", "Type"]
    assert registry.recognise(header, Path("b.csv")).name == "signed-no-account"


def test_recognise_lists_the_supported_formats_when_none_match() -> None:
    registry = FormatRegistry.load(TEST_FORMATS)
    with pytest.raises(DataError) as caught:
        registry.recognise(["When", "Details"], Path("a.csv"))
    assert str(caught.value) == (
        "a.csv: header matches no supported format; supported formats: "
        "debit-credit-balance, signed-no-account"
    )


def test_recognise_lists_the_matching_formats_when_several_match(tmp_path: Path) -> None:
    second = VALID.replace('"mine"', '"other"')
    path = _write_formats(tmp_path, VALID + second)
    registry = FormatRegistry.load(path)
    with pytest.raises(DataError) as caught:
        registry.recognise(["Date", "Narrative", "Amount"], Path("a.csv"))
    assert str(caught.value) == (
        "a.csv: header matches more than one format: mine, other; name one with --format"
    )


def test_a_named_format_reports_the_missing_columns() -> None:
    fmt = FormatRegistry.load(TEST_FORMATS).get("signed-no-account")
    assert fmt is not None
    assert fmt.missing_columns(["Posted", "Amount"]) == ("Description", "Type")
