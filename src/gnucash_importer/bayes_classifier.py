"""Score candidate accounts for one row from the book's own cleaned Bayesian history.

Combined-evidence scoring (research.md D-003): every cleaned token found as a substring of
the row's narrative contributes its per-account counts, summed, never multiplied. The margin
rule (D-004) then decides whether one account's combined score is clear enough to trust
without a human looking at it — this is the direct fix for the single-token false-positive
incident that caused the earlier substring-matching version to be reverted.
"""

from collections.abc import Mapping

from gnucash_importer.book import BookAccounts
from gnucash_importer.models import BayesMatch

MARGIN_RATIO = 2.0
MIN_DISTINCT_TOKENS = 2
MIN_WINNING_SCORE = 2


def _matching_tokens(
    narrative: str, cleaned: Mapping[str, Mapping[str, int]]
) -> list[tuple[str, Mapping[str, int]]]:
    folded = narrative.casefold()
    return [
        (token, target_counts)
        for token, target_counts in cleaned.items()
        if token.casefold() in folded
    ]


def score_candidates(narrative: str, cleaned: Mapping[str, Mapping[str, int]]) -> dict[str, int]:
    """Sum every cleaned token found (case-insensitively, by substring) in `narrative`.

    Returns account guid -> combined score: the total historical evidence, across every
    matching token, that ever pointed at that account (research.md D-003, D-006).
    """
    scores: dict[str, int] = {}
    for _token, target_counts in _matching_tokens(narrative, cleaned):
        for guid, count in target_counts.items():
            scores[guid] = scores.get(guid, 0) + count
    return scores


def classify(
    narrative: str, cleaned: Mapping[str, Mapping[str, int]], accounts: BookAccounts
) -> BayesMatch | None:
    """Return the winning account only when all four margin conditions hold (research.md D-004).

    1. Exactly one candidate has the single highest score.
    2. That score is at least MARGIN_RATIO times the runner-up's (or there is no runner-up).
    3. At least MIN_DISTINCT_TOKENS distinct surviving tokens contributed to the winner.
    4. The winning score is at least MIN_WINNING_SCORE.

    Otherwise None (FR-005): the row falls through to Imbalance exactly as without this
    feature.
    """
    scores = score_candidates(narrative, cleaned)
    if not scores:
        return None
    ranked = sorted(scores.values(), reverse=True)
    winning_score = ranked[0]
    winners = [guid for guid, score in scores.items() if score == winning_score]
    if len(winners) != 1:
        return None
    winner_guid = winners[0]
    runner_up_score = ranked[1] if len(ranked) > 1 else 0
    if runner_up_score > 0 and winning_score < MARGIN_RATIO * runner_up_score:
        return None
    if winning_score < MIN_WINNING_SCORE:
        return None
    distinct_tokens = sum(
        1
        for _token, target_counts in _matching_tokens(narrative, cleaned)
        if winner_guid in target_counts
    )
    if distinct_tokens < MIN_DISTINCT_TOKENS:
        return None
    account = accounts.by_guid.get(winner_guid)
    if account is None:
        return None
    return BayesMatch(target_account=account, score=winning_score, runner_up_score=runner_up_score)
