# Research: Combined-Evidence Bayesian Categorisation

The four clarification-shaped questions (default posture, retrospective population, Imbalance-
originated history, cleanup execution point) were already resolved in `spec.md`'s
Clarifications session (2026-12-21). This file covers the implementation-level decisions
`/speckit-clarify` does not reach: the scoring formula, module boundaries, tokenisation, the
staleness anchor, and the retrospective check's leakage control.

## D-001: Cleanup logic is extracted into one shared module, not duplicated a third time

**Decision**: A new module, `bayes_cleanup.py`, holds the seven data-quality criteria (amount-
like, numeric/id-like, too-short, dead-account, seen-once, stale-for-24-months, orphaned-from-
registers) as pure functions operating on the parsed `bayes: Mapping[str, Mapping[str,
Mapping[str, int]]]` shape `book.load_bayes_data()` already returns. `suggest_rules.py` is
refactored to call it instead of its own partial `_is_noise`/`_resolve_targets` (which today
only implement five of the seven criteria — it never gained the recency/orphaned checks
`scripts/clean_bayes.py` added later this session). The new classifier module (D-002) calls
the same functions.

**Rationale**: Today the five original criteria live in `suggest_rules.py` and the recency
criteria were only ever added to the one-off `scripts/clean_bayes.py`, which works by regex
text-surgery on the raw XML, not the parsed `bayes` mapping. FR-003 requires `import` to apply
all seven criteria itself; writing them a third time (or extending `suggest_rules.py` alone,
leaving the script and the classifier to drift apart again) would repeat exactly the
duplication Principle I rules out. `scripts/clean_bayes.py` keeps its own regex-level
`should_drop()` (it inherently works on text, not Python objects) but imports the same
threshold constants and the token/account-level predicates (noise pattern, min count, dead
account) from `bayes_cleanup.py`, so the numeric thresholds exist in exactly one place.

**Alternatives considered**: Leave `suggest_rules.py` and the new classifier each with their
own copy of the five original criteria, and leave the two recency criteria script-only.
Rejected: two of FR-003's seven required criteria would then not exist anywhere the classifier
can call them, and the five original ones would drift the next time either copy changes.

## D-002: A new `bayes_classifier.py` module; `suggest_rules.py` is not extended in place

**Decision**: Scoring and the margin decision live in a new module, `bayes_classifier.py`:
`clean_and_merge(bayes, accounts, existing_transactions, as_of) -> dict[str, dict[str, int]]`
(thin wrapper composing `bayes_cleanup.py`'s criteria plus `suggest_rules.py`'s existing
cross-bank-account merge), `score_candidates(narrative, cleaned) -> dict[str, int]` (D-003),
and `classify(narrative, cleaned) -> BayesMatch | None` (D-004).

**Rationale**: `suggest_rules.py`'s job is to produce a human-reviewed TOML file for a
separate command; this feature's job is to make a same-run, auto-applied decision inside
`import`. They share cleanup (D-001) but are a different concern — matches the one-module-one-
concern convention `transfer.py`/`rules.py` already set (`specs/004-transfers-and-rules`
research.md D-002).

**Alternatives considered**: Add a `bayes_rule_set()`-style function directly inside
`suggest_rules.py` (this was tried earlier in this session, as an uncommitted, later fully
reverted change). Rejected again here: it conflated "suggest a TOML a human reviews" with
"auto-apply a decision," which is exactly the distinction FR-008/FR-009 now make explicit
rather than implicit.

## D-003: Scoring combines evidence by summing matching tokens' counts, not multiplying probabilities

**Decision**: `score_candidates(narrative, cleaned)` checks, for every cleaned token, whether
it is a case-insensitive substring of `narrative` (the same primitive `RuleSet.match()` and
`scripts/clean_bayes.py`'s recency check already use — D-004 in `specs/004-transfers-and-
rules`'s research.md). For every token that matches, its per-account counts are added into
that account's running score. The result is one integer score per candidate account: the total
count of historical evidence, across every surviving token found in this row's description,
that ever pointed at that account.

**Rationale**: GnuCash's own Bayesian matcher is a true naive-Bayes classifier (per-token
conditional probabilities combined multiplicatively via Bayes' theorem) — but replicating its
exact probability model is not published and not necessary to satisfy FR-002's actual
requirement, which is "combine the evidence of every token together," not "reproduce GnuCash's
internal arithmetic exactly." A plain evidence sum is auditable (a user can read "leads 42 to
3" directly off the preview), proportionate (Principle IV — no new dependency, no floating-
point model to validate), and — critically — already structurally fixes the failure mode that
caused the revert: a single coincidentally-unambiguous token can no longer single-handedly
decide a row, because D-004's margin and distinct-token checks run against the *summed* score,
not any one token's own count.

**Alternatives considered**: A true naive-Bayes log-probability combination (as GnuCash's own
matcher does). Rejected for this iteration: it requires modelling the probability of *no* token
matching an account too (naive Bayes needs both positive and negative evidence), which
`import-map-bayes`'s counts-only data cannot supply without assumptions this spec does not
make; the simpler additive score is easier to validate against the retrospective check
(SC-001/SC-002) and can be replaced later without changing any FR, since FRs are written
against outcomes, not the formula (spec.md Assumptions).

## D-004: The margin requires both a score ratio and at least two distinct corroborating tokens

**Decision**: `classify(narrative, cleaned)` returns the winning account only when **all** of:

1. Exactly one candidate account has the single highest score.
2. That score is at least `MARGIN_RATIO` (2.0) times the second-highest candidate's score (or
   there is no second candidate at all, i.e. only one account has any evidence).
3. At least `MIN_DISTINCT_TOKENS` (2) distinct surviving tokens contributed to the winning
   account's score.
4. The winning score is at least `MIN_WINNING_SCORE` (2).

Otherwise it returns `None` (FR-005) and the row falls through to `Imbalance` exactly as
today.

**Rationale**: Condition 3 is the direct fix for the incident that caused the revert: "CHOICE",
"Spring", "MARKET" each looked unambiguous *alone*; requiring at least two independently-
surviving tokens to agree on the same account means one coincidentally-clean word can never
again single-handedly decide a row — the narrative has to contain multiple pieces of
historical evidence pointing the same way. Conditions 1-2-4 are the "defined margin" FR-004
asks for, expressed as a ratio (robust to accounts with very different absolute transaction
volumes) plus an absolute floor (so two accounts each with score 1 vs 0 do not count as a
20x-looking "clear win" on noise-level evidence).

**Alternatives considered**: A margin based only on the ratio, with no distinct-token minimum
(this was the exact shape of the reverted single-token version once a result had more than one
candidate token; it still failed, because a row can contain exactly one cleaned token and nothing else, reproducing the single-token problem whenever a narrative happens to contain only
one historically-informative word). Rejected for the reason stated: the distinct-token
condition is what actually changes the risk profile, not the ratio alone. The three constants
are intentionally simple integers/ratios, not learned or configurable in v1, consistent with
spec.md's Assumptions that the exact numbers are an implementation decision validated against
the retrospective check (D-008) rather than fixed analytically here.

## D-005: The staleness anchor is today's real date, not the book's latest transaction date

**Decision**: `bayes_cleanup.py`'s stale-for-24-months criterion anchors "now" to
`datetime.date.today()` when called from `import` (and from the classifier's cleanup step).
`scripts/clean_bayes.py` keeps its own anchor — the book's own latest transaction date — only
for itself, documented as a quirk of validating against sample data whose transaction dates
are fictionally in the future.

**Rationale**: `import` runs against a book that is, by definition, being updated right now;
real wall-clock "today" is what "unused in 24 months" means to an actual user. The one-off
script's anchor-to-last-transaction was only ever a workaround so it could be validated against
this project's fictionally-dated sample books without every token looking artificially stale;
that workaround has no reason to leak into the shipped feature.

**Alternatives considered**: Anchor `import` to the book's latest transaction date too, for
consistency with the script. Rejected: it would make the shipped feature's staleness check
depend on which book happens to be open rather than on the actual calendar, which is the wrong
behaviour for a production feature, however convenient it was for one validation script.

## D-006: Tokens are matched against the narrative by substring, not re-tokenised

**Decision**: `score_candidates` never tokenises the incoming row's narrative itself; it only
ever tests whether each *cleaned bayes token* (already produced by GnuCash's own tokeniser) is
a substring of the narrative, case-insensitive.

**Rationale**: GnuCash's own tokeniser stems and truncates words in ways this project does not
control or fully know (observed this session: "deposi" from "DEPOSIT", "TRANSPORT" from
"TRANSPORTFORNSW"). Re-tokenising the narrative independently and trying to match tokens
exactly would systematically miss real evidence. Substring containment is the same primitive
already proven out by `RuleSet.match()` and `scripts/clean_bayes.py`'s recency check — reusing
it rather than inventing a second tokenisation strategy keeps exactly one definition of "does
this token apply to this narrative" in the codebase.

**Alternatives considered**: Implement GnuCash's own C tokeniser/stemmer in Python to match
tokens exactly. Rejected: undocumented, high effort, and substring containment already proved
adequate for `RuleSet`'s explicit, human-reviewed rules — the combined-evidence and margin
checks (D-004) are what make it safe here, not a more precise tokeniser.

## D-007: `CategorisationOutcome` gains one new optional field, mirroring `matched_rule`

**Decision**: `models.py`'s `CategorisationOutcome` gains `bayes_match: BayesMatch | None`
(new dataclass: `target_account: BookAccount`, `score: int`, `runner_up_score: int`). The
three-way preview distinction (FR-007) reads directly off the two optional fields: `matched_rule
is not None` → rule; else `bayes_match is not None` → this method; else → `Imbalance`.

**Rationale**: Exactly the pattern `specs/004-transfers-and-rules` set for `matched_rule` itself
(research.md D-006) — a result object `cli.py` can read for both the dry-run preview and, on
`--apply`, what actually got written, without recomputing anything twice.

**Alternatives considered**: A `CategorisationSource` enum field instead of a second optional
object. Rejected: an enum alone would lose the score/runner-up detail FR-007's "visibly
distinguished" preview line wants to show (`SC-003` requires a user to tell the source without
reading code; showing "leads 42 to 3" is more convincing than a bare label).

## D-008: The retrospective check is a new subcommand, following `suggest-rules`'s precedent

**Decision**: A new subcommand, `bayes-accuracy --book BOOK` (no other flags — `/speckit-
analyze` finding F9 removed an earlier, stray `[--rules FILE]` mention that no contract, task
or FR ever defined a purpose for), loads the book's existing transactions and its own Bayesian
history, and for every transaction already posted to
a real target account (per FR-009) or to Imbalance (per FR-013), re-derives what
`bayes_classifier.classify()` would propose using a **leave-one-out** cleaned history: for the
transaction under evaluation, each cleaned token found in its own narrative has its count
against the transaction's *actual* target account decremented by 1 before scoring, then
restored afterward.

**Rationale**: `import-map-bayes` stores only cumulative counts, with no per-transaction
attribution and no historical snapshots — a true point-in-time replay (only counting evidence
that existed before this transaction's own date) would require reconstructing GnuCash's own
internal counting algorithm retroactively, which is disproportionate (Principle IV) and not
something this project can verify against GnuCash's real behaviour. Leave-one-out is the
cheapest available control that still satisfies FR-010's actual intent — a transaction's own
contribution to the evidence must not be what gets it "correctly" categorised — using only the
data `import-map-bayes` actually contains.

**Alternatives considered**: Score every historical transaction against the full, un-adjusted
current cleaned history (no leave-one-out). Rejected outright by FR-010; it would let every
transaction's own historical categorisation count as evidence for itself, inflating the
reported accuracy in exactly the way `suggest_rules`'s "unambiguous in training data" already
proved unreliable once.

## D-009: `--no-bayes-categorisation` is the opt-out flag's name

**Decision**: `import` gains `--no-bayes-categorisation` (store_true), matching the exact flag
name an earlier, since-reverted attempt this session already used and tested.

**Rationale**: No reason to invent a new name for a flag whose shape (default-on, explicit
opt-out) was already decided (Clarifications Q1) and already prototyped under this name;
reusing it costs nothing and avoids an unnecessary bikeshed.

**Alternatives considered**: `--skip-bayes-categorisation`, matching `--skip-unreconciled-
accounts`'s verb. Deferred, not rejected: either name is acceptable CLI style; `--no-*` already
has one precedent in this codebase's own history for this exact feature, so it wins on
consistency with prior art alone.

## D-010: `reconcile` is unchanged

**Decision**: No change to `reconcile.py` or the `reconcile` subcommand.

**Rationale**: Identical reasoning to `specs/004-transfers-and-rules` research.md D-008 —
`reconcile` never writes a new transaction, so it never decides where a new split's balancing
leg goes; a transaction this feature routes to a real account instead of `Imbalance` is
reconciled on its own merits exactly like any other split, regardless of which module decided
its target account.

**Alternatives considered**: None seriously considered; this mirrors settled prior art
directly.
