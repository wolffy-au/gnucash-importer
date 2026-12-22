from datetime import date, timedelta
from pathlib import Path

from fixtures import parser_book as pb
from gnucash_importer.bayes_cleanup import STALE_AFTER_DAYS
from gnucash_importer.book import load_bayes_data, load_book_accounts
from gnucash_importer.models import CategoryRule, ExistingTransaction
from gnucash_importer.rules import RuleSet
from gnucash_importer.suggest_rules import SuggestedRule, render_toml, suggest_rules

TODAY = date(2026, 12, 21)


def _transaction(description: str, when: date = TODAY) -> ExistingTransaction:
    return ExistingTransaction(guid="g", date=when, description=description, splits=())


def test_only_the_clean_unambiguous_token_is_suggested(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = load_bayes_data(book_path)
    transactions = (_transaction("COFFEE at the shop"),)

    suggestions = suggest_rules(bayes, accounts, transactions=transactions, as_of=TODAY)

    assert suggestions == (
        SuggestedRule(pattern="COFFEE", account_full_name="Assets:Bank:Spare", count=5),
    )


def test_noise_and_ambiguous_tokens_are_never_suggested(book_path: Path) -> None:
    """ONCE (seen once), AT (too short), 12.34 (amount-like), 000-111 (reference-code-like)
    and SHARED (ambiguous) are all dropped; GHOST only ever points at a deleted account."""
    accounts = load_book_accounts(book_path)
    bayes = load_bayes_data(book_path)
    transactions = (
        _transaction("COFFEE ONCE AT 12.34 000-111 SHARED GHOST all in one description"),
    )

    suggestions = suggest_rules(bayes, accounts, transactions=transactions, as_of=TODAY)

    patterns = {s.pattern for s in suggestions}
    assert patterns == {"COFFEE"}


def test_a_token_already_matched_by_an_existing_rule_is_skipped(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = load_bayes_data(book_path)
    transactions = (_transaction("COFFEE at the shop"),)
    existing = RuleSet(
        (CategoryRule(pattern="COFFEE", target_account=accounts.by_guid[pb.BILLS_GUID]),)
    )

    suggestions = suggest_rules(bayes, accounts, existing, transactions, as_of=TODAY)

    assert suggestions == ()


def test_counts_for_the_same_token_are_merged_across_bank_accounts(book_path: Path) -> None:
    """A token split 1/1 across two bank accounts' own Bayesian data is still unambiguous
    once merged, as long as the combined count for one target clears the minimum and no
    other target survives."""
    accounts = load_book_accounts(book_path)
    bayes = {
        pb.EVERYDAY_GUID: {"PARKING": {pb.SPARE_GUID: 1}},
        pb.BILLS_GUID: {"PARKING": {pb.SPARE_GUID: 1}},
    }
    transactions = (_transaction("PARKING fee"),)

    suggestions = suggest_rules(bayes, accounts, transactions=transactions, as_of=TODAY)

    assert suggestions == (
        SuggestedRule(pattern="PARKING", account_full_name="Assets:Bank:Spare", count=2),
    )


def test_a_stale_token_is_never_suggested(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"OLDSHOP": {pb.SPARE_GUID: 5}}}
    old_date = TODAY - timedelta(days=STALE_AFTER_DAYS + 1)
    transactions = (_transaction("OLDSHOP purchase", old_date),)

    assert suggest_rules(bayes, accounts, transactions=transactions, as_of=TODAY) == ()


def test_an_orphaned_token_never_in_any_register_is_never_suggested(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    bayes = {pb.EVERYDAY_GUID: {"NEVERSEEN": {pb.SPARE_GUID: 5}}}
    transactions = (_transaction("something else entirely"),)

    assert suggest_rules(bayes, accounts, transactions=transactions, as_of=TODAY) == ()


def test_render_toml_is_valid_and_round_trips_through_tomllib() -> None:
    import tomllib

    rules = (
        SuggestedRule(pattern="COFFEE", account_full_name="Assets:Bank:Spare", count=5),
        SuggestedRule(pattern='QUOTE"MARK', account_full_name="Assets:Bank:Bills", count=3),
    )

    text = render_toml(rules)
    document = tomllib.loads(text)

    assert document["rule"][0] == {"pattern": "COFFEE", "account": "Assets:Bank:Spare"}
    assert document["rule"][1] == {"pattern": 'QUOTE"MARK', "account": "Assets:Bank:Bills"}


def test_render_toml_with_no_suggestions_is_still_valid_toml() -> None:
    import tomllib

    text = render_toml(())
    document = tomllib.loads(text)

    assert "rule" not in document
