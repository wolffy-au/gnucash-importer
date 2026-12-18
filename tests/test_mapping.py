from pathlib import Path

import pytest

from fixtures import parser_book as pb
from gnucash_importer.book import BookAccounts, load_book_accounts
from gnucash_importer.mapping import (
    MappingOutcome,
    MappingSource,
    last4,
    resolve_account,
)
from gnucash_importer.models import BookAccount


@pytest.fixture
def accounts(book_path: Path) -> BookAccounts:
    return load_book_accounts(book_path)


def _account(guid: str, name: str, code: str | None, placeholder: bool = False) -> BookAccount:
    return BookAccount(
        guid=guid, full_name=name, account_type="BANK", code=code, placeholder=placeholder
    )


def test_last4_is_the_last_four_digits() -> None:
    assert last4("000111222333") == "2333"
    assert last4("000-111 2223-33") == "2333"


def test_last4_of_a_short_or_digitless_value() -> None:
    assert last4("12") == "12"
    assert last4("ETH_AUD") == "_AUD"


def test_the_csv_account_map_resolves_first(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.HOME_LOAN_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.RESOLVED
    assert mapping.source is MappingSource.CSV_MAP
    assert mapping.account is not None
    assert mapping.account.full_name == "Liabilities:Home Loan"
    assert mapping.last4 == "0111"


def test_a_csv_map_hit_wins_over_a_matching_code() -> None:
    mapped = _account("m", "Assets:Mapped", None)
    coded = _account("c", "Assets:Coded", "000-111 222333")
    accounts = BookAccounts(
        by_guid={"m": mapped, "c": coded}, csv_account_map={"000111222333": "m"}
    )
    mapping = resolve_account("000111222333", accounts)
    assert mapping.account == mapped
    assert mapping.source is MappingSource.CSV_MAP


def test_a_code_with_separators_matches_on_digits(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.EVERYDAY_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.RESOLVED
    assert mapping.source is MappingSource.CODE
    assert mapping.account is not None
    assert mapping.account.full_name == "Assets:Bank:Everyday"
    assert mapping.last4 == "2333"


def test_a_unique_digit_suffix_code_matches(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.BILLS_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.RESOLVED
    assert mapping.source is MappingSource.CODE
    assert mapping.account is not None
    assert mapping.account.full_name == "Assets:Bank:Bills"


def test_an_exact_code_wins_over_suffix_codes() -> None:
    exact = _account("e", "Assets:Exact", "000111222333")
    suffix = _account("s", "Assets:Suffix", "2333")
    accounts = BookAccounts(by_guid={"e": exact, "s": suffix}, csv_account_map={})
    assert resolve_account("000111222333", accounts).account == exact


def test_a_resolved_mapping_has_no_candidates(accounts: BookAccounts) -> None:
    assert resolve_account(pb.EVERYDAY_NUMBER, accounts).candidates == ()
