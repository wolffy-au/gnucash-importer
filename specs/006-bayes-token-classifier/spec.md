# Feature Specification: Combined-Evidence Bayesian Categorisation

**Feature Branch**: `006-bayes-token-classifier`

**Created**: 2026-12-21

**Status**: Draft

**Input**: User description: "Add a second-tier automatic categorisation step to import, run
after explicit --rules matching and before falling back to posting a row to Imbalance. Today,
a row with no matching explicit rule always lands in Imbalance even when the book's own
GnuCash-learned history (import-map-bayes) already has enough evidence to categorise it
correctly. For each uncategorised row, score every candidate target account by combining the
evidence of all tokens in the row's description together — not by matching on a single token
in isolation. (A single-token substring-match version of this was built and rejected: real
bank data showed ordinary words and place-name fragments — "CHOICE", "Spring", "MARKET" —
getting treated as decisive just because they were unambiguous by coincidence in one
household's limited history. The combined-evidence approach must not repeat that failure
mode.) Reuse the book's own Bayesian data only after the existing data-quality cleanup
(amount-like, numeric/id-like, too-short, dead-account, seen-once, stale-for-24-months,
orphaned-from-registers — already implemented in scripts/clean_bayes.py and
suggest_rules.py). Auto-categorise a row only when one account's combined score clearly leads
every other candidate by a defined margin; otherwise leave the row exactly as today (human
review / Imbalance), never guessing under uncertainty. In the dry-run preview, show which
matches came from this method, visibly separate from explicit-rule matches and from Imbalance
fallback, so a user can review before --apply. Provide an opt-out flag. Before this can be
trusted as default-on behaviour, there must be a way to validate its accuracy retrospectively
against the book's own already-categorised transaction history (so a user — or this project's
own tests — can measure a real correct/incorrect rate, not just 'unambiguous in training
data')."

## Clarifications

### Session 2026-12-21

- Q: Should this method default to on (opt-out, as the original request phrased it) or default
  to off until the user has run the retrospective accuracy check and explicitly turns it on? →
  A: Default **on**; a flag opts out. Matches the original request's wording.
- Q: Should the retrospective accuracy check only count historical transactions no current
  `--rules` entry would have matched, or count every already-categorised transaction
  regardless of whether a rule would also match it? → A: Count **every** already-categorised
  transaction, rule-matchable or not.
- Q: Should a historical transaction originally posted to Imbalance (no real account was ever
  chosen for it) count as correct, incorrect, or be excluded from the retrospective check's
  ratio? → A: Count it as **incorrect** whenever this method would have proposed any real
  account for it — it had no real account, so confidently proposing one is a wrong answer.
- Q: Does "the existing data-quality cleanup" (FR-003) mean the book must already have been
  run through `scripts/clean_bayes.py` ahead of time, or should `import` apply that same
  cleanup logic itself on every run? → A: `import` applies the cleanup logic **itself**,
  in-memory, every run, straight from the book's raw `import-map-bayes` data — no separate
  step to forget.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Rows with no explicit rule still get categorised correctly (Priority: P1)

A user runs `import` against a bank export. Many rows have no matching entry in their
`--rules` file, but the GnuCash book already holds years of the user's own manually-approved
categorisation history for similar transactions. Today those rows are posted to Imbalance and
need manual re-categorisation later. The user wants the book's own history to do that work
automatically, without introducing new miscategorisations.

**Why this priority**: This is the entire point of the feature — it is what makes `import`
materially more useful without the user writing more rules by hand.

**Independent Test**: Run `import` (dry-run) on a CSV containing a row whose description
matches no `--rules` entry, against a book whose cleaned Bayesian history has strong,
unambiguous combined evidence for one target account for that row. Confirm the preview shows
that row categorised to the correct account, attributed to this method.

**Acceptance Scenarios**:

1. **Given** a row with no matching explicit rule and a book whose cleaned historical data
   gives one target account a combined score clearly ahead of every other candidate, **When**
   `import` runs, **Then** the row is categorised to that account and the preview marks the
   match as coming from the book's learned history, distinct from explicit-rule matches.
2. **Given** the same row and the same account scores, but the user passed the opt-out flag,
   **When** `import` runs, **Then** the row is left uncategorised (falls through to Imbalance)
   exactly as it did before this feature existed.

---

### User Story 2 - Ambiguous or weak evidence never produces a guess (Priority: P1)

A user has rows where the book's history gives no account a clear lead — multiple accounts
have comparable historical support, or none has enough. The user needs these rows to behave
exactly as before (manual review / Imbalance), never auto-categorised on a weak or
coin-flip basis.

**Why this priority**: This is the safety property the whole feature exists to guarantee. A
prior single-token version of this failed exactly here — ordinary words and place-name
fragments looked unambiguous in one household's limited history and were wrongly trusted.
Without a hard guarantee that ambiguous/weak cases are left alone, the feature is not safe to
ship.

**Independent Test**: Run `import` (dry-run) against a row whose combined scores across
candidate accounts are close, or whose supporting tokens were all removed by the existing
data-quality cleanup. Confirm the row is left uncategorised, identically to today's
no-match behaviour.

**Acceptance Scenarios**:

1. **Given** a row where the two best-scoring candidate accounts are within the defined
   margin of each other, **When** `import` runs, **Then** neither account is auto-selected and
   the row falls through to today's existing behaviour (Imbalance / manual review).
2. **Given** a row whose description contains no token that survives the existing
   data-quality cleanup (amount-like, numeric/id-like, too-short, dead-account, seen-once,
   stale-for-24-months, orphaned-from-registers all excluded), **When** `import` runs,
   **Then** the row is left uncategorised, the same as if this feature did not exist.

---

### User Story 3 - A user can check how trustworthy this is before relying on it (Priority: P2)

Before a user turns this on for real imports (or before it is considered safe to default to
on), they want to know how accurate it actually is against their own book — not a claim about
"unambiguous training data," but a measured correct/incorrect rate against transactions the
user has already categorised by hand.

**Why this priority**: The single-token approach looked safe by its own internal "unambiguous"
test and was still wrong in practice. A retrospective accuracy check against real, already-
categorised history is the only way to catch that class of failure before it reaches a live
import.

**Independent Test**: Run the retrospective check against a book with existing, already-
categorised transactions. Confirm it reports how many of those transactions this method would
have categorised, and what fraction of those would have been correct versus wrong.

**Acceptance Scenarios**:

1. **Given** a book with transactions already posted to real (non-Imbalance) accounts,
   **When** the user runs the retrospective accuracy check, **Then** the system reports, for
   each such transaction, whether this method (using only history available before that
   transaction) would have proposed the same account, and gives an overall correct/incorrect
   rate.
2. **Given** a retrospective run with a low correct rate, **When** the user reviews the
   report, **Then** the report is specific enough (e.g. which accounts or description patterns
   are most often wrong) to decide whether to raise the confidence margin, exclude more data,
   or not enable the feature at all.

---

### Edge Cases

- A row's description contains tokens that support several different accounts, with no clear
  winner once weak/noisy tokens are excluded: treated as ambiguous (User Story 2), never
  decided by whichever token happens to be processed first.
- A row's description is entirely made up of tokens excluded by the existing data-quality
  cleanup: treated the same as a row with no learned history at all.
- An explicit `--rules` entry and this method would both match the same row: the explicit
  rule always wins; this method is never consulted for that row.
- The book has no cleaned Bayesian history at all (e.g. a brand-new book, or one never
  cleaned): this method categorises nothing, and every row behaves exactly as it does today.
- A user runs the retrospective accuracy check against a book with too few already-categorised
  transactions to be statistically meaningful: the report says so rather than presenting a
  rate as if it were reliable.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: `import` MUST attempt this method for a row only when no explicit `--rules`
  entry matches that row.
- **FR-002**: For each such row, the system MUST score every candidate target account using
  the combined evidence of every token in the row's description together, not the evidence of
  any single token considered alone.
- **FR-003**: `import` MUST apply the existing data-quality cleanup (amount-like,
  numeric/id-like, too-short, dead-account, seen-once, stale-for-24-months,
  orphaned-from-registers) to the book's raw Bayesian history itself, in-memory, on every run,
  and compute scores only from what survives that cleanup. A book is never required to have
  been run through a separate cleanup step first.
- **FR-004**: The system MUST auto-categorise a row to a candidate account only when that
  account's combined score leads every other candidate's by at least a defined margin; the
  margin MUST be documented and consistent across runs.
- **FR-005**: When no candidate account meets that margin (including when a row has no
  evidence to score at all), the system MUST leave the row uncategorised by this method,
  falling through to the existing behaviour (Imbalance / manual review) exactly as if this
  feature did not exist.
- **FR-006**: The system MUST never modify, reorder, or bypass explicit `--rules` matching;
  this method only ever runs for rows explicit rules did not already resolve.
- **FR-007**: In the dry-run preview, a row categorised by this method MUST be visibly and
  unambiguously distinguished from a row categorised by an explicit rule and from a row
  falling back to Imbalance.
- **FR-008**: This method MUST be enabled by default for every `import` run. The system MUST
  provide a way for the user to disable it entirely for a run (opt-out), in which case every
  row behaves exactly as it did before this feature existed.
- **FR-009**: The system MUST provide a way to run a retrospective accuracy check against a
  book's own already-categorised transaction history, reporting what fraction of those
  transactions this method would have categorised, and of those, what fraction would have
  matched the account the user actually chose.
- **FR-010**: The retrospective accuracy check MUST use, for each historical transaction it
  evaluates, only history that would genuinely have been available before that transaction
  occurred — it must not let a transaction's own outcome leak into the evidence scored for it.
- **FR-011**: The retrospective accuracy check MUST flag when it is run against too little
  already-categorised history to produce a meaningful rate, rather than reporting a rate
  without that caveat.
- **FR-012**: Applying a row categorised by this method MUST remain subject to the same
  dry-run-by-default, backup-before-`--apply`, and non-destructive-write guarantees that apply
  to every other write this tool makes.
- **FR-013**: A historical transaction originally posted to Imbalance (no real target account
  was ever chosen for it) MUST count as incorrect in the retrospective check's ratio whenever
  this method would have proposed any real account for it.

### Key Entities

- **Candidate account score**: The combined evidence, for one row and one candidate target
  account, computed from every surviving token in the row's description and the book's
  cleaned Bayesian history. Not persisted; computed fresh per row per run.
- **Categorisation outcome**: Per row, which method produced its category (explicit rule,
  this combined-evidence method, or none/Imbalance) — needed so the preview and any written
  record can distinguish them.
- **Retrospective accuracy report**: Per evaluated historical transaction, the account this
  method would have proposed (if any) versus the account the user actually chose, rolled up
  into an overall correct/incorrect rate and a breakdown of where it disagreed.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: On a book with real transaction history, the retrospective accuracy check
  reports a correct rate, and that rate is based on at least 100 already-categorised
  transactions (or the check explicitly states it has fewer and the rate is not meaningful).
- **SC-002**: In a dry run against real bank data, zero rows are auto-categorised to an
  account by this method when another candidate account's combined score is within the
  defined margin — i.e. no row is ever decided by a close call.
- **SC-003**: A user can tell, for every row in the dry-run preview, which of the three
  possible sources (explicit rule, this method, or none/Imbalance) produced its category,
  without reading code or logs.
- **SC-004**: Turning on the opt-out flag reproduces, row for row, exactly the categorisation
  outcomes `import` would have produced before this feature existed.
- **SC-005**: Across a full real import run, the number of rows left for manual review
  (Imbalance) decreases compared to running the same import with this method disabled, with
  zero increase in the number of rows categorised to the wrong account as judged by the
  retrospective accuracy check's own measurement on that book.

## Assumptions

- The existing data-quality cleanup criteria (amount-like, numeric/id-like, too-short,
  dead-account, seen-once, stale-for-24-months, orphaned-from-registers), already proven out
  in `scripts/clean_bayes.py` and `suggest_rules.py`, are the criteria this feature applies
  itself at `import` time; it reuses their logic rather than requiring either script to have
  been run against the book beforehand.
- "Combining the evidence of every token together" means a scoring method in the same family
  as GnuCash's own Bayesian matcher (multiple independent pieces of per-token evidence
  combined into one per-account score), not a vote among single-token substring matches — the
  exact scoring formula is a planning-stage decision, not a specification-stage one.
- The defined margin (FR-004) and the "too little history" threshold (FR-011) are concrete
  numbers decided during planning/implementation, validated against the retrospective accuracy
  check rather than fixed a priori in this spec.
- This method never calls an external AI service; it is a deterministic function of the
  book's own data. Principle IX's "human in the loop" spirit still applies: anything the
  margin does not clearly support is left for human review, same as AI suggestions below
  threshold are today.
- Retrospective accuracy checking is a standalone report (e.g. its own command/flag), not a
  gate that blocks `import` itself; a user decides from its output whether to enable or
  disable the feature.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | This method as an `<<extend>>` of `import`'s existing rule-matching use case, falling back to `Imbalance`; the retrospective check as a separate use case. |
| Activity | [Used](diagrams/activity-row-scoring.puml) | The per-row decision flow: opt-out check, cleanup, combined scoring, margin check, `Imbalance` fallback. |
| State machine | [Used](diagrams/state-row-categorisation.puml) | One row's categorisation outcome lifecycle — RuleMatched, BayesEvaluated, BayesMatched or Imbalance. |
| Timing | [Used](diagrams/timing-staleness-window.puml) | A new timing concern: a token's 24-month staleness window (FR-003), analogous to `specs/004-transfers-and-rules`'s pairing-window timing diagram. |
| Sequence | [Used](diagrams/sequence-import-with-bayes.puml) | How one `import` run orders rule matching, the in-memory cleanup, combined scoring and the write. |
| Class (conceptual) | [Used](diagrams/class-domain.puml) | Candidate Account Score, Categorisation Outcome, Retrospective Accuracy Report, Cleaned Bayesian Token and their relationships. |
| Object | [Used](diagrams/object-row-example.puml) | A worked example per user story: a clear-leader row and an ambiguous (tied-score) row. |
| Communication | Not used | Adds no information beyond the sequence diagram. |
| Interaction overview | Not used | Adds no information beyond the activity/sequence diagrams. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | Deferred to plan | The new module boundary (scoring logic) is a design decision for `plan.md`, not the spec. |
| Package | Deferred to plan | Follows from the component decision above. |
| Profile | Not used | No custom UML stereotypes are needed. |

Diagrams for this feature are stored in `specs/006-bayes-token-classifier/diagrams/`.
