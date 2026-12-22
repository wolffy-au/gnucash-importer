# Data Model: Combined-Evidence Bayesian Categorisation

Design-level types this feature adds or extends. `spec.md`'s Key Entities section is the
conceptual version of these; this is the one `tasks.md` and the implementation work from.

## New types (`models.py`)

### `BayesMatch`

What the classifier decided for one row, when it decided anything (research.md D-004, D-007).

| Field | Type | Notes |
|---|---|---|
| `target_account` | `BookAccount` | The winning candidate account. |
| `score` | `int` | The winning account's combined score (D-003). |
| `runner_up_score` | `int` | The second-highest candidate's score, or `0` if none; shown in the preview so a user can see the margin, not just the winner. |

### `RetrospectiveOutcome`

One historical transaction's result from `bayes-accuracy` (FR-009..FR-011, FR-013). Revised
per `/speckit-analyze` finding F2: FR-009 asks for two distinct fractions — "what fraction of
those transactions this method would have categorised" (an attempt), and, of those, "what
fraction would have matched" — which a single `correct: bool | None` field could not express
without conflating a safe decline with a wrong guess.

| Field | Type | Notes |
|---|---|---|
| `transaction` | `ExistingTransaction` | The historical transaction evaluated. |
| `actual_account_guid` | `str \| None` | The account the user actually chose; `None` when the transaction was originally posted to Imbalance (no real choice was ever made — FR-013). |
| `proposed` | `BayesMatch \| None` | What the classifier would have proposed, using leave-one-out history (research.md D-008); `None` when no account met the margin. |
| `outcome` | `Literal["correct", "wrong", "declined", "not_comparable"]` | `"correct"`: `proposed is not None` and its account matches `actual_account_guid`. `"wrong"`: `proposed is not None` and it does not match (covers both a real-account mismatch and FR-013's Imbalance-originated-but-proposed case). `"declined"`: `proposed is None` and `actual_account_guid is not None` — the method stayed silent on a transaction that did have a real answer; distinct from `"wrong"` because declining is the *safe* behaviour FR-005/User Story 2 exists to encourage, not a failure. `"not_comparable"`: `proposed is None` and `actual_account_guid is None` — nothing to compare either way. |

### `RetrospectiveReport`

The rolled-up result of one `bayes-accuracy` run (FR-009, FR-011).

| Field | Type | Notes |
|---|---|---|
| `outcomes` | `tuple[RetrospectiveOutcome, ...]` | Every evaluated transaction. |
| `evaluated_count` | `int` | `len(outcomes)`. |
| `attempted_count` | `int` | Outcomes where `proposed is not None` — `correct_count + wrong_count`. Answers FR-009's first fraction: "what fraction of those transactions this method would have categorised" (`attempted_count / evaluated_count`). |
| `correct_count` | `int` | Outcomes where `outcome == "correct"`. |
| `wrong_count` | `int` | Outcomes where `outcome == "wrong"`. Answers FR-009's second fraction together with `correct_count`: "of those [attempted], what fraction would have matched" (`correct_count / attempted_count`). |
| `declined_count` | `int` | Outcomes where `outcome == "declined"` — a real account existed but the method stayed silent; reported separately so a cautious classifier is never scored the same as a wrong one (`/speckit-analyze` F2). |
| `not_comparable_count` | `int` | Outcomes where `outcome == "not_comparable"` (Imbalance-originated, nothing proposed). |
| `too_little_history` | `bool` | `True` when `evaluated_count` is below the "meaningful rate" floor (FR-011, SC-001: 100). |

## Extended types

### `CategorisationOutcome` (extends `specs/004-transfers-and-rules`'s type)

One new field, following the precedent `matched_rule` already set (research.md D-007):

| Field | Type | Notes |
|---|---|---|
| `bayes_match` | `BayesMatch \| None` | `None` when a rule already matched (FR-006), the method is disabled (FR-008), or no account met the margin (FR-005). Never set at the same time as a rule match — `matched_rule is not None` always takes priority when reading which source produced the outcome. |

The three-way source for the dry-run preview (FR-007) and `SC-003` is read, not stored
separately:

```text
source = (
    "rule" if outcome.matched_rule is not None
    else "bayes" if outcome.bayes_match is not None
    else "imbalance"
)
```

## New module boundary (`bayes_cleanup.py`, `bayes_classifier.py`, `bayes_accuracy.py`)

Not `models.py` types — pure functions, mirroring `transfer.py`/`rules.py`'s existing shape
(research.md D-001, D-002, D-008; `bayes_accuracy.py` as its own peer module, not folded into
`cli.py`, per `/speckit-analyze` finding F1):

| Function | Signature | Notes |
|---|---|---|
| `bayes_cleanup.clean(bayes, accounts, existing, as_of)` | `-> dict[str, dict[str, int]]` | Merges across bank accounts, then applies all seven criteria. Shared by `suggest_rules.py`, `bayes_classifier.py` and `bayes_accuracy.py`. |
| `bayes_classifier.score_candidates(narrative, cleaned)` | `-> dict[str, int]` | Account guid → combined score (D-003). |
| `bayes_classifier.classify(narrative, cleaned)` | `-> BayesMatch \| None` | Applies the margin/distinct-token/floor rule (D-004); resolves the winning guid to a `BookAccount` via the caller-supplied `BookAccounts`. |
| `bayes_accuracy.evaluate(book)` | `-> RetrospectiveReport` | Loads existing transactions and cleaned bayes history, applies the leave-one-out adjustment per transaction (D-008) directly on the `cleaned` mapping `bayes_cleanup.clean()` returns, calls `bayes_classifier.classify()` for each, and rolls up into a `RetrospectiveReport`. The leave-one-out adjustment itself has no separate exported function — it is private to this module, which is also why its tests belong in `tests/test_bayes_accuracy.py`, not `tests/test_bayes_classifier.py` (`/speckit-analyze` finding F8). |

## Design-level class diagram

![Design-level class diagram: new and extended models](diagrams/class-design.svg)

*Source: [`diagrams/class-design.puml`](diagrams/class-design.puml).*

## State and lifecycle

`spec.md`'s state machine (`diagrams/state-row-categorisation.puml`) already describes the
behavioural lifecycle these types implement; no new state is introduced at the design level
beyond what `CategorisationOutcome.matched_rule`/`.bayes_match` directly represent.

## Validation rules

- **FR-002 / FR-003**: `score_candidates` only ever sums counts for tokens that survived
  `bayes_cleanup.clean()`; a token excluded by any of the seven criteria contributes nothing,
  to any account, ever.
- **FR-004 / FR-005**: `classify()` returns a `BayesMatch` only when D-004's four conditions
  all hold; otherwise `None`, and the row falls through to `Imbalance` exactly as without this
  feature.
- **FR-006**: `_categorise()` (cli.py) calls `bayes_classifier.classify()` only for rows where
  `rule_set.match()` already returned `None`.
- **FR-010 / FR-013**: `bayes-accuracy`'s leave-one-out adjustment and Imbalance-originated
  handling live entirely in the new `bayes_accuracy.py` module; they never touch `import`'s
  own cleaned history, which always reflects the book's true current state.
- **FR-009**: `RetrospectiveReport.attempted_count` and `.correct_count`/`.wrong_count`
  together give both fractions FR-009 asks for; `.declined_count` is never folded into
  `.wrong_count`, so a cautious classifier that mostly stays silent is never reported as
  equally unsafe as one that confidently guesses wrong (`/speckit-analyze` F2).
