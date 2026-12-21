"""Suggest categorisation rules from the book's own GnuCash Bayesian import data (issue #5).

GnuCash's own CSV/OFX/QIF importers already learn, for every account the user has ever
manually categorised in GnuCash itself, which description words ("tokens") tend to point at
which target account (`import-map-bayes`, read by `book.load_bayes_data`). Measured on a real
household book (issue #5): most of that data is noise — amounts, reference numbers, and
tokens seen only once — but what is left, once cleaned, is real evidence requiring no AI call
and no network access. This module cleans it and turns what remains into this tool's own
`[[rule]]` TOML, ready for `import --rules`.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from gnucash_importer.book import BookAccounts
from gnucash_importer.rules import RuleSet

MIN_TOKEN_LENGTH = 3
MIN_TOKEN_COUNT = 2  # drop a token seen only once (issue #5: ~39% of all tokens)
# Amounts ($5.00), reference numbers (#1234), dates (2026-12-21) and codes (000-111): none
# of these recur as real evidence (issue #5's one-off book cleanup validated this pattern
# against a real book's import-map-bayes data before it was folded in here).
_NOISE_LIKE = re.compile(r"^[#$]?-?[\d.,/-]+%?$")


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
) -> tuple[SuggestedRule, ...]:
    """Clean `bayes` and keep only tokens that resolve, unambiguously, to one real account.

    `bayes` is merged across every bank account before filtering (issue #5's data is kept
    per bank account, but this tool's rules match a row's narrative regardless of which
    account it came from). Dropped: amount-like and purely numeric tokens, short tokens,
    tokens seen only once, tokens pointing at a deleted, placeholder or Imbalance account,
    tokens with more than one surviving candidate account, and any token an existing rule
    would already match (so re-running this after adopting earlier suggestions never offers
    a duplicate).
    """
    merged = _merge_tokens(bayes)
    suggestions: list[SuggestedRule] = []
    for token, target_counts in merged.items():
        if _is_noise(token):
            continue
        resolved = _resolve_targets(target_counts, accounts)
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


def _merge_tokens(
    bayes: Mapping[str, Mapping[str, Mapping[str, int]]],
) -> dict[str, dict[str, int]]:
    merged: dict[str, dict[str, int]] = {}
    for token_counts in bayes.values():
        for token, target_counts in token_counts.items():
            totals = merged.setdefault(token, {})
            for target_guid, count in target_counts.items():
                totals[target_guid] = totals.get(target_guid, 0) + count
    return merged


def _resolve_targets(target_counts: Mapping[str, int], accounts: BookAccounts) -> dict[str, int]:
    resolved: dict[str, int] = {}
    for guid, count in target_counts.items():
        if count < MIN_TOKEN_COUNT:
            continue
        account = accounts.by_guid.get(guid)
        if account is None or account.placeholder or account.full_name.startswith("Imbalance"):
            continue
        resolved[guid] = count
    return resolved


def _is_noise(token: str) -> bool:
    stripped = token.strip()
    return len(stripped) < MIN_TOKEN_LENGTH or bool(_NOISE_LIKE.match(stripped))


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
