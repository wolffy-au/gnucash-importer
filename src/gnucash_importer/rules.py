"""Categorisation rules, loaded from a TOML rules file (contracts/cli.md `--rules FILE`).

Loading and validating are two steps, mirroring `parsers/formats.py` (research.md D-003):
`RulesFile.load()` parses and structurally validates the file alone; `validate_rules()`
resolves each rule's account against the book, eagerly, before any row is categorised.
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

from gnucash_importer.book import BookAccounts
from gnucash_importer.errors import Problem, RulesFileError
from gnucash_importer.models import CategoryRule

_RULE_KEY = "rule"
_RULE_SETTINGS = ("pattern", "account")


@dataclass(frozen=True, slots=True)
class _RawRule:
    """One rule as parsed, before its account is resolved against the book."""

    pattern: str
    account: str


@dataclass(frozen=True, slots=True)
class RulesFile:
    """The rules loaded from one rules file, not yet resolved against a book."""

    source: str  # the file, as named in messages
    raw_rules: tuple[_RawRule, ...]

    @classmethod
    def load(cls, path: Path) -> "RulesFile":
        """Load and structurally validate the rules file at `path`.

        Raises RulesFileError listing every problem in the file (FR-015). A path that
        cannot be opened is the caller's usage error (OSError propagates).
        """
        path = path.resolve()
        data = path.read_bytes()
        return cls(source=str(path), raw_rules=_RulesFileParser(path).parse(data))


@dataclass(frozen=True, slots=True)
class RuleSet:
    """Validated rules, in file order; matches a narrative against them (research.md D-004)."""

    rules: tuple[CategoryRule, ...]

    def match(self, narrative: str) -> CategoryRule | None:
        """Return the first rule (in file order) whose pattern is a substring of `narrative`.

        Case-insensitive (FR-008a); `None` when no rule matches (FR-012).
        """
        folded = narrative.casefold()
        for rule in self.rules:
            if rule.pattern.casefold() in folded:
                return rule
        return None


def validate_rules(
    raw_rules: tuple[_RawRule, ...], accounts: BookAccounts
) -> tuple[CategoryRule, ...]:
    """Resolve every rule's account against the book, eagerly (FR-009).

    Raises RulesFileError naming every offending rule and account; nothing is categorised
    or written when any rule fails to resolve (research.md D-003).
    """
    problems: list[Problem] = []
    rules: list[CategoryRule] = []
    for index, raw in enumerate(raw_rules, 1):
        field = f"rule {index}: account"
        account = accounts.by_full_name(raw.account)
        if account is None:
            problems.append(Problem(f'"{raw.account}" is not an account in the book', field=field))
        elif account.placeholder:
            problems.append(
                Problem(
                    f'"{raw.account}" is a placeholder account that cannot hold transactions',
                    field=field,
                )
            )
        else:
            rules.append(CategoryRule(pattern=raw.pattern, target_account=account))
    if problems:
        raise RulesFileError(problems)
    return tuple(rules)


class _RulesFileParser:
    """Parses one rules file, collecting a problem for each invalid setting."""

    def __init__(self, file: Path) -> None:
        self.file = file
        self.problems: list[Problem] = []

    def parse(self, data: bytes) -> tuple[_RawRule, ...]:
        """Return the file's raw rules, or raise RulesFileError listing every problem."""
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            self._fail(None, "not valid UTF-8 text; save the rules file as UTF-8")
        try:
            document = tomllib.loads(text)
        except tomllib.TOMLDecodeError as error:
            self._fail(None, f"invalid TOML: {error}")
        tables = self._tables(document)
        rules = [self._rule(index, table) for index, table in enumerate(tables, 1)]
        if self.problems:
            raise RulesFileError(self.problems)
        return tuple(rule for rule in rules if rule is not None)

    def _problem(self, field: str | None, message: str) -> None:
        self.problems.append(Problem(message, file=self.file, field=field))

    def _fail(self, field: str | None, message: str) -> NoReturn:
        self._problem(field, message)
        raise RulesFileError(self.problems)

    def _tables(self, document: Mapping[str, Any]) -> list[dict[str, Any]]:
        for key in document:
            if key != _RULE_KEY:
                self._problem(key, "unknown setting")
        tables = document.get(_RULE_KEY, [])
        if not isinstance(tables, list) or not all(isinstance(t, dict) for t in tables):
            self._fail(_RULE_KEY, "must be a list of [[rule]] tables")
        if not tables:
            self._fail(None, "no rules defined")
        return tables

    def _rule(self, index: int, table: Mapping[str, Any]) -> _RawRule | None:
        prefix = f"rule {index}: "
        before = len(self.problems)
        for key in table:
            if key not in _RULE_SETTINGS:
                self._problem(f"{prefix}{key}", "unknown setting")
        pattern = self._text(prefix, table, "pattern")
        account = self._text(prefix, table, "account")
        if len(self.problems) > before or pattern is None or account is None:
            return None
        return _RawRule(pattern=pattern, account=account)

    def _text(self, prefix: str, table: Mapping[str, Any], key: str) -> str | None:
        field = f"{prefix}{key}"
        if key not in table:
            self._problem(field, "is required")
            return None
        value = table[key]
        if not isinstance(value, str) or not value.strip():
            self._problem(field, "must be non-empty text")
            return None
        return value.strip()
