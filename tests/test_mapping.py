from pathlib import Path

import pytest

from fixtures import parser_book as pb
from gnucash_importer.book import BookAccounts, load_book_accounts
from gnucash_importer.errors import DataError
from gnucash_importer.mapping import (
    MappingOutcome,
    MappingSource,
    last4,
    resolve_account,
    resolve_named,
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


def test_only_ascii_digits_count() -> None:
    assert last4("12²³") == "12"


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


# --- User story 2: outcomes that are not a single usable account --------------------------


def test_an_unmapped_value_is_skipped(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.UNMAPPED_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.SKIPPED
    assert mapping.account is None
    assert mapping.source is None
    assert mapping.last4 == "0888"


def test_two_suffix_matches_are_ambiguous_and_never_picked(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.AMBIGUOUS_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.AMBIGUOUS
    assert mapping.account is None
    assert {a.full_name for a in mapping.candidates} == {
        "Assets:Bank:Old Savings",
        "Assets:Bank:Spare",
    }


def test_two_exact_code_matches_are_ambiguous() -> None:
    one = _account("1", "Assets:One", "000-111-222-333")
    two = _account("2", "Assets:Two", "000111222333")
    accounts = BookAccounts(by_guid={"1": one, "2": two}, csv_account_map={})
    mapping = resolve_account("000111222333", accounts)
    assert mapping.outcome is MappingOutcome.AMBIGUOUS
    assert mapping.candidates == (one, two)


def test_a_placeholder_reached_by_code_is_reported(accounts: BookAccounts) -> None:
    mapping = resolve_account(pb.PLACEHOLDER_NUMBER, accounts)
    assert mapping.outcome is MappingOutcome.PLACEHOLDER
    assert mapping.account is not None
    assert mapping.account.full_name == "Assets:Bank"
    assert mapping.source is MappingSource.CODE


def test_a_placeholder_reached_by_the_csv_map_is_reported() -> None:
    holder = _account("p", "Assets:Holder", None, placeholder=True)
    accounts = BookAccounts(by_guid={"p": holder}, csv_account_map={"000111222333": "p"})
    mapping = resolve_account("000111222333", accounts)
    assert mapping.outcome is MappingOutcome.PLACEHOLDER
    assert mapping.source is MappingSource.CSV_MAP


def test_a_stale_csv_map_entry_does_not_fall_back_to_codes() -> None:
    coded = _account("c", "Assets:Coded", "000111222333")
    accounts = BookAccounts(by_guid={"c": coded}, csv_account_map={"000111222333": "gone"})
    mapping = resolve_account("000111222333", accounts)
    assert mapping.outcome is MappingOutcome.STALE_MAP
    assert mapping.account is None
    assert mapping.source is MappingSource.CSV_MAP


def test_the_book_stale_entry_is_reported(accounts: BookAccounts) -> None:
    assert resolve_account(pb.STALE_NUMBER, accounts).outcome is MappingOutcome.STALE_MAP


def test_a_value_without_digits_is_looked_up_in_the_csv_map_only() -> None:
    mapped = _account("m", "Assets:Crypto", None)
    letters = _account("l", "Assets:Letters", "ABC")
    accounts = BookAccounts(by_guid={"m": mapped, "l": letters}, csv_account_map={"ETH_AUD": "m"})
    assert resolve_account("ETH_AUD", accounts).account == mapped
    assert resolve_account("ABC", accounts).outcome is MappingOutcome.SKIPPED


def test_codes_without_digits_never_match_by_suffix() -> None:
    letters = _account("l", "Assets:Letters", "N/A")
    accounts = BookAccounts(by_guid={"l": letters}, csv_account_map={})
    assert resolve_account("000111222333", accounts).outcome is MappingOutcome.SKIPPED


# --- User story 4: the named account for a format with no account column ------------------


def test_a_named_account_resolves_by_full_name(accounts: BookAccounts) -> None:
    mapping = resolve_named("Assets:Bank:Everyday", accounts)
    assert mapping.outcome is MappingOutcome.RESOLVED
    assert mapping.source is MappingSource.NAMED
    assert mapping.last4 is None
    assert mapping.account is not None
    assert mapping.account.guid == pb.EVERYDAY_GUID


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (None, "--account: this format has no account column; name the GnuCash account"),
        ("Assets:Nope", '--account: "Assets:Nope" is not an account in the book'),
        (
            "Assets:Bank",
            '--account: "Assets:Bank" is a placeholder account that cannot hold transactions',
        ),
    ],
)
def test_a_missing_unknown_or_placeholder_named_account_is_a_data_error(
    accounts: BookAccounts, name: str | None, expected: str
) -> None:
    with pytest.raises(DataError) as caught:
        resolve_named(name, accounts)
    assert str(caught.value) == expected
