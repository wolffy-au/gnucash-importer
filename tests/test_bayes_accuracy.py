from datetime import date
from decimal import Decimal
from pathlib import Path

from fixtures import parser_book as pb
from gnucash_importer.bayes_accuracy import (
    MIN_MEANINGFUL_HISTORY,
    _actual_account_guid,
    _outcome_kind,
    _roll_up,
    _without_own_contribution,
    evaluate,
)
from gnucash_importer.book import BookAccounts
from gnucash_importer.models import (
    BayesMatch,
    BookAccount,
    ExistingSplit,
    ExistingTransaction,
    RetrospectiveOutcome,
)

SPARE_GUID = "spare"
IMBALANCE_GUID = "imbalance"
BANK_GUID = "bank"


def _accounts() -> BookAccounts:
    by_guid = {
        SPARE_GUID: BookAccount(
            guid=SPARE_GUID,
            full_name="Assets:Bank:Spare",
            account_type="BANK",
            code=None,
            placeholder=False,
        ),
        IMBALANCE_GUID: BookAccount(
            guid=IMBALANCE_GUID,
            full_name="Imbalance-AUD",
            account_type="BANK",
            code=None,
            placeholder=False,
        ),
        BANK_GUID: BookAccount(
            guid=BANK_GUID,
            full_name="Assets:Bank:Everyday",
            account_type="BANK",
            code=None,
            placeholder=False,
        ),
    }
    return BookAccounts(by_guid=by_guid, csv_account_map={})


def _split(account_guid: str) -> ExistingSplit:
    return ExistingSplit(
        guid="s",
        account_guid=account_guid,
        amount=Decimal("0"),
        reconciled_state="n",
        reconciled_date=None,
        online_id=None,
    )


def _transaction(description: str, splits: tuple[ExistingSplit, ...]) -> ExistingTransaction:
    return ExistingTransaction(
        guid="t", date=date(2026, 11, 1), description=description, splits=splits
    )


def test_actual_account_guid_is_none_when_posted_to_imbalance() -> None:
    accounts = _accounts()
    transaction = _transaction("coffee", (_split(BANK_GUID), _split(IMBALANCE_GUID)))

    assert _actual_account_guid(transaction, accounts) is None


def test_actual_account_guid_resolves_the_non_bank_split() -> None:
    by_guid = dict(_accounts().by_guid)
    by_guid["expense"] = BookAccount(
        guid="expense",
        full_name="Expenses:Dining",
        account_type="EXPENSE",
        code=None,
        placeholder=False,
    )
    accounts = BookAccounts(by_guid=by_guid, csv_account_map={})
    transaction = _transaction("coffee", (_split(BANK_GUID), _split("expense")))

    assert _actual_account_guid(transaction, accounts) == "expense"


def test_without_own_contribution_decrements_only_the_actual_account() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5, "other": 3}}
    transaction = _transaction("my COFFEE run", ())

    adjusted = _without_own_contribution(cleaned, transaction, SPARE_GUID)

    assert adjusted == {"COFFEE": {SPARE_GUID: 4, "other": 3}}


def test_without_own_contribution_drops_the_token_entirely_when_count_reaches_zero() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 1}}
    transaction = _transaction("my COFFEE run", ())

    adjusted = _without_own_contribution(cleaned, transaction, SPARE_GUID)

    assert adjusted == {}


def test_without_own_contribution_is_untouched_when_actual_guid_is_none() -> None:
    cleaned = {"COFFEE": {SPARE_GUID: 5}}
    transaction = _transaction("my COFFEE run", ())

    assert _without_own_contribution(cleaned, transaction, None) == cleaned


def test_outcome_kind_correct_when_proposed_matches_actual() -> None:
    account = _accounts().by_guid[SPARE_GUID]
    proposed = BayesMatch(target_account=account, score=5, runner_up_score=0)

    assert _outcome_kind(proposed, SPARE_GUID) == "correct"


def test_outcome_kind_wrong_when_proposed_disagrees_with_actual() -> None:
    account = _accounts().by_guid[SPARE_GUID]
    proposed = BayesMatch(target_account=account, score=5, runner_up_score=0)

    assert _outcome_kind(proposed, BANK_GUID) == "wrong"


def test_outcome_kind_declined_when_nothing_proposed_but_a_real_account_existed() -> None:
    assert _outcome_kind(None, SPARE_GUID) == "declined"


def test_outcome_kind_not_comparable_when_neither_side_has_an_answer() -> None:
    assert _outcome_kind(None, None) == "not_comparable"


def test_roll_up_counts_every_outcome_kind() -> None:
    account = _accounts().by_guid[SPARE_GUID]
    match = BayesMatch(target_account=account, score=5, runner_up_score=0)
    transaction = _transaction("x", ())
    outcomes = (
        RetrospectiveOutcome(transaction, SPARE_GUID, match, "correct"),
        RetrospectiveOutcome(transaction, BANK_GUID, match, "wrong"),
        RetrospectiveOutcome(transaction, SPARE_GUID, None, "declined"),
        RetrospectiveOutcome(transaction, None, None, "not_comparable"),
    )

    report = _roll_up(outcomes)

    assert report.evaluated_count == 4
    assert report.attempted_count == 2
    assert report.correct_count == 1
    assert report.wrong_count == 1
    assert report.declined_count == 1
    assert report.not_comparable_count == 1


def test_roll_up_flags_too_little_history_below_the_floor() -> None:
    report = _roll_up(())
    assert report.too_little_history is True


def test_roll_up_does_not_flag_too_little_history_at_the_floor() -> None:
    account = _accounts().by_guid[SPARE_GUID]
    match = BayesMatch(target_account=account, score=5, runner_up_score=0)
    transaction = _transaction("x", ())
    outcomes = tuple(
        RetrospectiveOutcome(transaction, SPARE_GUID, match, "correct")
        for _ in range(MIN_MEANINGFUL_HISTORY)
    )

    assert _roll_up(outcomes).too_little_history is False


def test_evaluate_declines_rather_than_guesses_on_a_single_token_real_transaction(
    tmp_path: Path,
) -> None:
    """A real (non-Imbalance) counter account exists, but only one surviving token
    corroborates it, so the margin's distinct-token condition declines rather than guesses."""
    custom_bayes = pb._bayes_map({"OLDSHOP": {pb.HOME_LOAN_GUID: 5}})
    xml = pb.book_xml().replace(pb._BAYES_MAP, custom_bayes)
    xml = xml.replace(pb._BAYES_HISTORY_TRANSACTION, "").replace(
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">1</gnc:count-data>',
    )
    xml = xml.replace(
        "<trn:description>Opening balance</trn:description>",
        "<trn:description>Opening balance OLDSHOP</trn:description>",
    )
    xml = xml.replace(
        f'<split:account type="guid">{pb.IMBALANCE_GUID}</split:account>',
        f'<split:account type="guid">{pb.HOME_LOAN_GUID}</split:account>',
    )
    book = tmp_path / "book.gnucash"
    book.write_bytes(xml.encode("utf-8"))

    report = evaluate(book)

    assert report.evaluated_count == 1
    outcome = report.outcomes[0]
    assert outcome.actual_account_guid == pb.HOME_LOAN_GUID
    assert outcome.proposed is None
    assert outcome.outcome == "declined"


def test_evaluate_against_the_real_book_reports_both_existing_transactions(
    book_path: Path,
) -> None:
    report = evaluate(book_path)

    assert report.evaluated_count == 2
    assert report.too_little_history is True


def test_evaluate_declines_a_single_token_match_even_with_its_own_full_history(
    tmp_path: Path,
) -> None:
    """A single surviving token can never satisfy MIN_DISTINCT_TOKENS, leave-one-out or
    not; the transaction here is itself posted to Imbalance, so it is "not_comparable", but
    the classifier must still decline (`proposed is None`) rather than propose anything."""
    custom_bayes = pb._bayes_map({"COFFEE": {pb.SPARE_GUID: 5}})
    xml = pb.book_xml().replace(pb._BAYES_MAP, custom_bayes)
    xml = xml.replace(pb._BAYES_HISTORY_TRANSACTION, "").replace(
        '<gnc:count-data cd:type="transaction">2</gnc:count-data>',
        '<gnc:count-data cd:type="transaction">1</gnc:count-data>',
    )
    xml = xml.replace(
        "<trn:description>Opening balance</trn:description>",
        "<trn:description>Opening balance COFFEE</trn:description>",
    )
    book = tmp_path / "book.gnucash"
    book.write_bytes(xml.encode("utf-8"))

    report = evaluate(book)

    assert report.evaluated_count == 1
    outcome = report.outcomes[0]
    assert outcome.proposed is None
    assert outcome.outcome == "not_comparable"
