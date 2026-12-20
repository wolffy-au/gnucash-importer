from pathlib import Path

import pytest

from gnucash_importer.book import BookAccounts
from gnucash_importer.errors import RulesFileError
from gnucash_importer.models import BookAccount, CategoryRule
from gnucash_importer.rules import RuleSet, RulesFile, _RawRule, validate_rules


def _account(**changes: object) -> BookAccount:
    values: dict[str, object] = {
        "guid": "g1",
        "full_name": "Expenses:Groceries",
        "account_type": "EXPENSE",
        "code": None,
        "placeholder": False,
    }
    values.update(changes)
    return BookAccount(**values)  # type: ignore[arg-type]


def _accounts(*accounts: BookAccount) -> BookAccounts:
    return BookAccounts(by_guid={a.guid: a for a in accounts}, csv_account_map={})


def _write_rules(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "rules.toml"
    path.write_text(text, encoding="utf-8")
    return path


VALID_ONE_RULE = """
[[rule]]
pattern = "grocer"
account = "Expenses:Groceries"
"""

VALID_TWO_RULES = """
[[rule]]
pattern = "grocer"
account = "Expenses:Groceries"

[[rule]]
pattern = "fuel"
account = "Expenses:Fuel"
"""


# --- T021: loading a valid rules file -------------------------------------------------------


def test_load_parses_one_rule_into_raw_rules(tmp_path: Path) -> None:
    path = _write_rules(tmp_path, VALID_ONE_RULE)
    rules_file = RulesFile.load(path)
    assert rules_file.source == str(path.resolve())
    (raw,) = rules_file.raw_rules
    assert raw.pattern == "grocer"
    assert raw.account == "Expenses:Groceries"


def test_load_keeps_file_order_for_multiple_rules(tmp_path: Path) -> None:
    path = _write_rules(tmp_path, VALID_TWO_RULES)
    rules_file = RulesFile.load(path)
    assert [raw.pattern for raw in rules_file.raw_rules] == ["grocer", "fuel"]
    assert [raw.account for raw in rules_file.raw_rules] == [
        "Expenses:Groceries",
        "Expenses:Fuel",
    ]


def test_load_propagates_oserror_for_an_unopenable_path(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.toml"
    with pytest.raises(OSError):
        RulesFile.load(missing)


# --- T022: malformed TOML --------------------------------------------------------------------


def test_load_raises_rules_file_error_on_malformed_toml(tmp_path: Path) -> None:
    path = _write_rules(tmp_path, "[[rule]\npattern = \n")
    with pytest.raises(RulesFileError) as caught:
        RulesFile.load(path)
    assert any("invalid TOML" in problem.message for problem in caught.value.problems)


def test_load_raises_rules_file_error_when_no_rules_defined(tmp_path: Path) -> None:
    path = _write_rules(tmp_path, "")
    with pytest.raises(RulesFileError) as caught:
        RulesFile.load(path)
    assert any("no rules defined" in problem.message for problem in caught.value.problems)


def test_load_raises_rules_file_error_for_an_unknown_top_level_key(tmp_path: Path) -> None:
    path = _write_rules(tmp_path, "other = 1\n" + VALID_ONE_RULE)
    with pytest.raises(RulesFileError) as caught:
        RulesFile.load(path)
    assert any(problem.field == "other" for problem in caught.value.problems)


def test_load_raises_rules_file_error_for_an_unknown_rule_key(tmp_path: Path) -> None:
    path = _write_rules(
        tmp_path,
        """
[[rule]]
pattern = "grocer"
account = "Expenses:Groceries"
colour = "green"
""",
    )
    with pytest.raises(RulesFileError) as caught:
        RulesFile.load(path)
    assert any(problem.field == "rule 1: colour" for problem in caught.value.problems)


# --- T023-T025: resolving accounts against the book -------------------------------------------


def test_validate_rules_resolves_every_account(tmp_path: Path) -> None:
    groceries = _account(guid="g1", full_name="Expenses:Groceries")
    fuel = _account(guid="g2", full_name="Expenses:Fuel", account_type="EXPENSE")
    accounts = _accounts(groceries, fuel)
    rules_file = RulesFile.load(_write_rules(tmp_path, VALID_TWO_RULES))
    resolved = validate_rules(rules_file.raw_rules, accounts)
    assert resolved == (
        CategoryRule(pattern="grocer", target_account=groceries),
        CategoryRule(pattern="fuel", target_account=fuel),
    )


def test_validate_rules_raises_for_a_missing_account() -> None:
    raw = (_RawRule(pattern="grocer", account="Expenses:Nope"),)
    accounts = _accounts(_account())
    with pytest.raises(RulesFileError) as caught:
        validate_rules(raw, accounts)
    (problem,) = caught.value.problems
    assert problem.field == "rule 1: account"
    assert "Expenses:Nope" in problem.message
    assert "not an account in the book" in problem.message


def test_validate_rules_raises_for_a_placeholder_account() -> None:
    placeholder = _account(guid="g1", full_name="Expenses:Groceries", placeholder=True)
    raw = (_RawRule(pattern="grocer", account="Expenses:Groceries"),)
    accounts = _accounts(placeholder)
    with pytest.raises(RulesFileError) as caught:
        validate_rules(raw, accounts)
    (problem,) = caught.value.problems
    assert problem.field == "rule 1: account"
    assert "Expenses:Groceries" in problem.message
    assert "placeholder" in problem.message


def test_validate_rules_collects_every_problem_before_raising() -> None:
    placeholder = _account(guid="g1", full_name="Expenses:Groceries", placeholder=True)
    raw = (
        _RawRule(pattern="grocer", account="Expenses:Groceries"),
        _RawRule(pattern="fuel", account="Expenses:Nope"),
    )
    accounts = _accounts(placeholder)
    with pytest.raises(RulesFileError) as caught:
        validate_rules(raw, accounts)
    assert [problem.field for problem in caught.value.problems] == [
        "rule 1: account",
        "rule 2: account",
    ]


# --- T026-T028: matching ------------------------------------------------------------------


def _rule_set(*rules: CategoryRule) -> RuleSet:
    return RuleSet(rules=rules)


def test_match_is_case_insensitive_substring_match() -> None:
    target = _account()
    rule = CategoryRule(pattern="grocer", target_account=target)
    rule_set = _rule_set(rule)
    matched = rule_set.match("GREENFIELD GROCER 0441")
    assert matched is rule


def test_match_returns_the_first_rule_in_file_order() -> None:
    first_target = _account(guid="g1", full_name="Expenses:Groceries")
    second_target = _account(guid="g2", full_name="Expenses:Food")
    first_rule = CategoryRule(pattern="grocer", target_account=first_target)
    second_rule = CategoryRule(pattern="grocer shop", target_account=second_target)
    rule_set = _rule_set(first_rule, second_rule)
    matched = rule_set.match("GROCER SHOP 123")
    assert matched is first_rule


def test_match_returns_none_when_nothing_matches() -> None:
    rule = CategoryRule(pattern="grocer", target_account=_account())
    rule_set = _rule_set(rule)
    assert rule_set.match("PETROL STATION 99") is None
