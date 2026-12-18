from pathlib import Path

from gnucash_importer.parsers.formats import (
    DebitCreditAmount,
    ExportFormat,
    FormatRegistry,
    RowOrder,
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
