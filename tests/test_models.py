import dataclasses
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from gnucash_importer.models import (
    BookAccount,
    CategorisationOutcome,
    CategoryRule,
    ImportBatch,
    ImportedTransaction,
    TransferPair,
    TransferPairingResult,
)


def _account(**changes: object) -> BookAccount:
    values: dict[str, object] = {
        "guid": "g1",
        "full_name": "Assets:Bank:Everyday",
        "account_type": "BANK",
        "code": "000-111",
        "placeholder": False,
    }
    values.update(changes)
    return BookAccount(**values)  # type: ignore[arg-type]


def _transaction(**changes: object) -> ImportedTransaction:
    values: dict[str, object] = {
        "account": _account(),
        "last4": "2333",
        "date": date(2026, 11, 5),
        "amount": Decimal("-12.50"),
        "narrative": 'Coffee, "large"',
        "bank_category": "POS",
        "bank_id": None,
        "balance_after": Decimal("100.00"),
        "format_name": "debit-credit-balance",
        "source_file": Path("nov.csv"),
        "source_line": 2,
    }
    values.update(changes)
    return ImportedTransaction(**values)  # type: ignore[arg-type]


def _category_rule(**changes: object) -> CategoryRule:
    values: dict[str, object] = {
        "pattern": "coffee",
        "target_account": _account(full_name="Expenses:Dining"),
    }
    values.update(changes)
    return CategoryRule(**values)  # type: ignore[arg-type]


def _categorisation_outcome(**changes: object) -> CategorisationOutcome:
    values: dict[str, object] = {
        "row": _transaction(),
        "matched_rule": _category_rule(),
        "target_account_guid": "g2",
    }
    values.update(changes)
    return CategorisationOutcome(**values)  # type: ignore[arg-type]


def _transfer_pair(**changes: object) -> TransferPair:
    values: dict[str, object] = {
        "row_a": _transaction(source_line=2),
        "row_b": _transaction(source_line=3, amount=Decimal("12.50")),
    }
    values.update(changes)
    return TransferPair(**values)  # type: ignore[arg-type]


def _pairing_result(**changes: object) -> TransferPairingResult:
    values: dict[str, object] = {
        "pairs": (_transfer_pair(),),
        "ambiguous": (_transaction(source_line=4),),
    }
    values.update(changes)
    return TransferPairingResult(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "make",
    [
        _account,
        _transaction,
        _category_rule,
        _categorisation_outcome,
        _transfer_pair,
        _pairing_result,
    ],
)
def test_records_are_frozen(make: object) -> None:
    record = make()  # type: ignore[operator]
    first_field = dataclasses.fields(record)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(record, first_field, None)


@pytest.mark.parametrize(
    "make",
    [
        _account,
        _transaction,
        _category_rule,
        _categorisation_outcome,
        _transfer_pair,
        _pairing_result,
    ],
)
def test_records_are_slotted(make: object) -> None:
    record = make()  # type: ignore[operator]
    assert not hasattr(record, "__dict__")


def test_book_accounts_compare_by_value() -> None:
    same_values = _account()
    assert _account() == same_values
    assert _account() != _account(code=None)


def test_transactions_compare_by_value_so_identical_rows_differ_only_by_line() -> None:
    same_values = _transaction()
    assert _transaction() == same_values
    assert _transaction() != _transaction(source_line=3)


def test_transfer_pairing_result_defaults_to_empty_tuples() -> None:
    result = TransferPairingResult()
    assert result.pairs == ()
    assert result.ambiguous == ()


def test_import_batch_transfer_and_categorisation_fields_default_to_empty_tuples() -> None:
    batch = ImportBatch(exports=(Path("nov.csv"),), new_rows=(_transaction(),))
    assert batch.transfer_pairs == ()
    assert batch.categorisations == ()
