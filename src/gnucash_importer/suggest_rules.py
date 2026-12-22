"""Suggest categorisation rules from the book's own GnuCash Bayesian import data (issue #5).

GnuCash's own CSV/OFX/QIF importers already learn, for every account the user has ever
manually categorised in GnuCash itself, which description words ("tokens") tend to point at
which target account (`import-map-bayes`, read by `book.load_bayes_data`). Measured on a real
household book (issue #5): most of that data is noise — amounts, reference numbers, and
tokens seen only once — but what is left, once cleaned, is real evidence requiring no AI call
and no network access. This module cleans it (via `bayes_cleanup.clean()`, shared with
`specs/006-bayes-token-classifier`'s classifier, research.md D-001) and turns what remains
into this tool's own `[[rule]]` TOML, ready for `import --rules`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from gnucash_importer.bayes_cleanup import clean
from gnucash_importer.book import BookAccounts
from gnucash_importer.models import ExistingTransaction
from gnucash_importer.rules import RuleSet


@dataclass(frozen=True, slots=True)
class SuggestedRule:
    """One candidate rule: a token that, after cleaning, points at exactly one account."""

    pattern: str
    account_full_name: str
    count: int


def suggest_rules(
    bayes: Mapping[str, Mapping[str, Mapping[str, int]]],
    accounts: BookAccounts,
    existing: RuleSet | None = None,
    transactions: tuple[ExistingTransaction, ...] = (),
    as_of: date | None = None,
) -> tuple[SuggestedRule, ...]:
    """Clean `bayes` (`bayes_cleanup.clean()`) and keep only tokens that resolve,
    unambiguously, to one real account.

    Dropped: amount-like and purely numeric tokens, short tokens, tokens seen only once,
    tokens pointing at a deleted, placeholder or Imbalance account, tokens stale or orphaned
    against `transactions` (as of `as_of`, default today), tokens with more than one
    surviving candidate account, and any token an existing rule would already match (so
    re-running this after adopting earlier suggestions never offers a duplicate).
    """
    cleaned = clean(bayes, accounts, transactions, as_of or date.today())
    suggestions: list[SuggestedRule] = []
    for token, resolved in cleaned.items():
        if len(resolved) != 1:
            continue
        if existing is not None and existing.match(token) is not None:
            continue
        target_guid, count = next(iter(resolved.items()))
        account_full_name = accounts.by_guid[target_guid].full_name
        suggestions.append(
            SuggestedRule(pattern=token, account_full_name=account_full_name, count=count)
        )
    return tuple(sorted(suggestions, key=lambda rule: (-rule.count, rule.pattern)))


def render_toml(rules: Sequence[SuggestedRule]) -> str:
    """Render `rules` as a `[[rule]]` TOML file, in the same shape `import --rules` reads.

    Every pattern and account name is the user's own data (merchant/payee text, account
    names they chose) — never commit the result (AGENTS.md: rules.toml is never committed).
    """
    header = (
        "# Suggested by `gnucash-importer suggest-rules` from the book's own GnuCash\n"
        "# Bayesian import data (issue #5). Review every rule before use: never commit\n"
        "# this file (it is derived from your own transaction history).\n"
    )
    if not rules:
        return header
    blocks = [
        f'\n[[rule]]\npattern = "{_toml_escape(rule.pattern)}"  # seen {rule.count} time(s)\n'
        f'account = "{_toml_escape(rule.account_full_name)}"\n'
        for rule in rules
    ]
    return header + "".join(blocks)


def _toml_escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
