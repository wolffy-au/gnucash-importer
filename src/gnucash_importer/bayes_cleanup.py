"""Clean the book's own GnuCash Bayesian import-map data before it is trusted as evidence.

Shared by `suggest_rules.py` and `bayes_classifier.py` (research.md D-001), so the seven
data-quality criteria — first measured against real household books in issue #5 and
validated there by `scripts/clean_bayes.py`'s standalone one-off cleanup, which predates
this module and keeps its own separate copy of the same criteria rather than importing
this one — exist in exactly one place for these two callers. A token surviving `clean()`
is real historical evidence; everything else is noise, a dead target, or too stale to trust.
"""

import re
from collections.abc import Mapping
from datetime import date

from gnucash_importer.book import BookAccounts
from gnucash_importer.models import ExistingTransaction

MIN_TOKEN_LENGTH = 3
MIN_TOKEN_COUNT = 2  # drop a token seen only once (issue #5: ~39% of all tokens)
STALE_AFTER_DAYS = 730  # ~24 months (research.md D-005)
# Amounts ($5.00), reference numbers (#1234), dates and codes (000-111): none of these
# recur as real evidence (issue #5's book cleanup validated this pattern).
_NOISE_LIKE = re.compile(r"^[#$]?-?[\d.,/-]+%?$")


def clean(
    bayes: Mapping[str, Mapping[str, Mapping[str, int]]],
    accounts: BookAccounts,
    existing: tuple[ExistingTransaction, ...],
    as_of: date,
) -> dict[str, dict[str, int]]:
    """Merge `bayes` across bank accounts, then drop every token failing any of the seven
    criteria: amount-like, numeric/id-like, too-short, pointing only at a dead/placeholder
    account, seen only once, stale (unseen in the registers for 24+ months as of `as_of`),
    or orphaned (its count exists but the token never appears in any existing transaction's
    description at all).

    Returns token -> surviving target account guid -> count. A token with no surviving
    target after dropping dead/placeholder guids is omitted entirely.
    """
    merged = _merge_tokens(bayes)
    cleaned: dict[str, dict[str, int]] = {}
    for token, target_counts in merged.items():
        if _is_noise(token):
            continue
        if not _recently_seen(token, existing, as_of):
            continue
        resolved = _resolve_targets(target_counts, accounts)
        if resolved:
            cleaned[token] = resolved
    return cleaned


def _merge_tokens(
    bayes: Mapping[str, Mapping[str, Mapping[str, int]]],
) -> dict[str, dict[str, int]]:
    """Merge token counts across bank accounts, folding case so the same real-world word
    seen under two different casings (e.g. an older "Woolworths" import next to a newer
    "WOOLWORTHS" one) is one piece of evidence, not two — `bayes_classifier.classify`'s
    MIN_DISTINCT_TOKENS margin exists to require independent evidence, which case variants
    of one word are not."""
    first_seen: dict[str, str] = {}  # casefolded -> first original-cased spelling
    merged: dict[str, dict[str, int]] = {}
    for token_counts in bayes.values():
        for token, target_counts in token_counts.items():
            key = token.casefold()
            display = first_seen.setdefault(key, token)
            totals = merged.setdefault(display, {})
            for target_guid, count in target_counts.items():
                totals[target_guid] = totals.get(target_guid, 0) + count
    return merged


def _is_noise(token: str) -> bool:
    stripped = token.strip()
    return len(stripped) < MIN_TOKEN_LENGTH or bool(_NOISE_LIKE.match(stripped))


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


def _recently_seen(token: str, existing: tuple[ExistingTransaction, ...], as_of: date) -> bool:
    """Whether `token` appears, as a substring, in some existing transaction's description
    dated within `STALE_AFTER_DAYS` of `as_of` — orphaned (never found at all) and stale
    (found, but only outside the window) tokens both fail here, since neither has usable
    recency evidence left (research.md D-005, D-006)."""
    folded = token.strip().casefold()
    return any(
        folded in transaction.description.casefold()
        and (as_of - transaction.date).days <= STALE_AFTER_DAYS
        for transaction in existing
    )
