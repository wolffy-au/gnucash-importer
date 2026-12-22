from datetime import date, timedelta
from pathlib import Path

from fixtures import parser_book as pb
from gnucash_importer.bayes_cleanup import STALE_AFTER_DAYS, clean
from gnucash_importer.book import load_bayes_data, load_book_accounts, load_existing_transactions
from gnucash_importer.models import BookAccount, ExistingTransaction

TODAY = date(2026, 12, 21)


def _book_account(**changes: object) -> BookAccount:
    values: dict[str, object] = {
        "guid": pb.SPARE_GUID,
        "full_name": "Assets:Bank:Spare",
        "account_type": "BANK",
        "code": None,
        "placeholder": False,
    }
    values.update(changes)
    return BookAccount(**values)  # type: ignore[arg-type]


def _transaction(description: str, when: date) -> ExistingTransaction:
    return ExistingTransaction(guid="g", date=when, description=description, splits=())


def test_only_the_clean_unambiguous_token_survives(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = load_bayes_data(book_path)
    existing = (_transaction("COFFEE at the shop", TODAY),)

    cleaned = clean(bayes, accounts, existing, TODAY)

    assert cleaned == {"COFFEE": {pb.SPARE_GUID: 5}}


def test_seen_once_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"PARKING": {pb.SPARE_GUID: 1}}}
    existing = (_transaction("PARKING fee", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_too_short_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"AT": {pb.SPARE_GUID: 5}}}
    existing = (_transaction("AT the shop", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_amount_like_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"12.34": {pb.SPARE_GUID: 5}}}
    existing = (_transaction("paid 12.34 today", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_numeric_id_like_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"000-111": {pb.SPARE_GUID: 5}}}
    existing = (_transaction("ref 000-111 paid", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_dead_account_target_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"GHOST": {pb.DELETED_GUID: 5}}}
    existing = (_transaction("GHOST town visit", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_placeholder_account_target_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"PLACEHOLD": {pb.BANK_GUID: 5}}}
    existing = (_transaction("PLACEHOLD payment", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_stale_token_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"OLDSHOP": {pb.SPARE_GUID: 5}}}
    old_date = TODAY - timedelta(days=STALE_AFTER_DAYS + 1)
    existing = (_transaction("OLDSHOP purchase", old_date),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_orphaned_token_never_in_any_register_is_dropped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"NEVERSEEN": {pb.SPARE_GUID: 5}}}
    existing = (_transaction("something else entirely", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {}


def test_counts_for_the_same_token_are_merged_across_bank_accounts(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {
        pb.EVERYDAY_GUID: {"PARKING": {pb.SPARE_GUID: 1}},
        pb.BILLS_GUID: {"PARKING": {pb.SPARE_GUID: 1}},
    }
    existing = (_transaction("PARKING fee", TODAY),)

    assert clean(bayes, accounts, existing, TODAY) == {"PARKING": {pb.SPARE_GUID: 2}}


def test_differently_cased_spellings_of_the_same_word_merge_into_one_token(
    book_path: Path,
) -> None:
    """A word seen under two casings across different historical imports (e.g.
    "Woolworths" and "WOOLWORTHS") must merge into one token, not two — otherwise
    `bayes_classifier.classify`'s MIN_DISTINCT_TOKENS margin, built to require genuinely
    independent evidence, is satisfied by what is really a single piece of evidence."""
    accounts = load_book_accounts(book_path)
    bayes = {
        pb.EVERYDAY_GUID: {"Woolworths": {pb.SPARE_GUID: 3}},
        pb.BILLS_GUID: {"WOOLWORTHS": {pb.SPARE_GUID: 3}},
    }
    existing = (_transaction("Woolworths purchase", TODAY),)

    cleaned = clean(bayes, accounts, existing, TODAY)

    assert len(cleaned) == 1
    ((_token, counts),) = cleaned.items()
    assert counts == {pb.SPARE_GUID: 6}


def test_real_book_bayes_data_round_trips_through_clean(book_path: Path) -> None:
    """`COFFEE` and `GROCER` corroborate each other via `_BAYES_HISTORY_TRANSACTION`
    (006-bayes-token-classifier T039); every other token is noise, ambiguous or orphaned."""
    accounts = load_book_accounts(book_path)
    bayes = load_bayes_data(book_path)
    existing = load_existing_transactions(book_path)

    cleaned = clean(bayes, accounts, existing, TODAY)

    assert cleaned == {
        "COFFEE": {pb.SPARE_GUID: 5},
        "GROCER": {pb.SPARE_GUID: 5},
    }
