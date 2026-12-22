from gnucash_importer.bayes_classifier import classify, score_candidates
from gnucash_importer.book import BookAccounts
from gnucash_importer.models import BayesMatch, BookAccount

SPARE_GUID = "spare"
BILLS_GUID = "bills"


def _accounts(*guids: str) -> BookAccounts:
    by_guid = {
        guid: BookAccount(
            guid=guid,
            full_name=f"Assets:Bank:{guid}",
            account_type="BANK",
            code=None,
            placeholder=False,
        )
        for guid in guids
    }
    return BookAccounts(by_guid=by_guid, csv_account_map={})


def test_score_candidates_sums_every_matching_token() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}, "SHOP": {SPARE_GUID: 3, BILLS_GUID: 1}}

    scores = score_candidates("COFFEE SHOP purchase", cleaned)

    assert scores == {SPARE_GUID: 8, BILLS_GUID: 1}


def test_score_candidates_ignores_tokens_not_in_the_narrative() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}}

    assert score_candidates("groceries", cleaned) == {}


def test_classify_accepts_a_clear_two_token_win() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}, "SHOP": {SPARE_GUID: 3}}
    accounts = _accounts(SPARE_GUID)

    match = classify("COFFEE SHOP purchase", cleaned, accounts)

    assert match == BayesMatch(
        target_account=accounts.by_guid[SPARE_GUID], score=8, runner_up_score=0
    )


def test_classify_rejects_a_single_distinct_token_even_with_a_huge_score() -> None:
    """Direct regression test for the reverted single-token incident: one coincidentally
    unambiguous word ("CHOICE"/"MARKET"-style) must never decide a row alone."""
    cleaned = {"MARKET": {SPARE_GUID: 50}}
    accounts = _accounts(SPARE_GUID)

    assert classify("MARKET purchase", cleaned, accounts) is None


def test_classify_rejects_when_margin_ratio_is_not_met() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 3, BILLS_GUID: 2}, "SHOP": {SPARE_GUID: 2, BILLS_GUID: 2}}
    accounts = _accounts(SPARE_GUID, BILLS_GUID)

    assert classify("COFFEE SHOP purchase", cleaned, accounts) is None


def test_classify_rejects_when_winning_score_is_below_the_floor() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 1}, "SHOP": {SPARE_GUID: 0, BILLS_GUID: 0}}
    accounts = _accounts(SPARE_GUID)

    assert classify("COFFEE SHOP", cleaned, accounts) is None


def test_classify_rejects_a_tie_for_highest_score() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 3}, "SHOP": {BILLS_GUID: 3}}
    accounts = _accounts(SPARE_GUID, BILLS_GUID)

    assert classify("COFFEE SHOP", cleaned, accounts) is None


def test_classify_returns_none_when_no_token_matches() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}}
    accounts = _accounts(SPARE_GUID)

    assert classify("groceries", cleaned, accounts) is None


def test_classify_returns_none_when_winner_is_not_a_known_account() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}, "SHOP": {SPARE_GUID: 3}}
    accounts = _accounts()  # winner guid resolves to nothing

    assert classify("COFFEE SHOP", cleaned, accounts) is None
