# Implementation Plan: Combined-Evidence Bayesian Categorisation

**Branch**: `006-bayes-token-classifier` | **Date**: 2026-12-21 | **Spec**: [spec.md](./spec.md)

## Summary

Add a second-tier, default-on categorisation step to `import`, run after explicit `--rules`
matching and before the `Imbalance` fallback: for every row no rule matched, score every
candidate account by summing the counts of every cleaned, surviving `import-map-bayes` token
found (by substring) in the row's narrative, and categorise the row only when one account
leads by a defined margin *and* at least two distinct tokens agree (research.md D-003, D-004)
— the second condition is the direct fix for the incident that sank an earlier, single-token
version of this idea. The seven data-quality criteria already proven out this session
(`suggest_rules.py`'s five, plus the two recency criteria `scripts/clean_bayes.py` added) are
extracted into one shared module, `bayes_cleanup.py`, and applied by `import` itself in-memory
on every run — no separate cleanup step to forget. A new `bayes-accuracy` command lets a user
measure this method's real correct/incorrect rate against the book's own already-categorised
history, with leave-one-out evidence exclusion so a transaction's own outcome never inflates
its own score. An opt-out flag, `--no-bayes-categorisation`, reproduces today's behaviour
exactly.

## Technical Context

**Language/Version**: Python 3.12 (`>=3.12,<3.13`)

**Primary Dependencies**: `defusedxml` (unchanged, read-only book scan), stdlib
`decimal`/`datetime` (staleness cutoff, research.md D-005), pytest. No new third-party
dependency.

**Storage**: Plain or gzip GnuCash XML books (read-only for this feature — it never writes a
new kind of data, only chooses a target account for a transaction `import_write.py` already
knows how to write); no database.

**Testing**: pytest, pytest-cov, synthetic fixture books (`tests/fixtures/parser_book.py`'s
existing `_BAYES_MAP`, extended with a second clean token agreeing with `COFFEE` to exercise
the two-distinct-token success path — quickstart.md Scenario 1)

**Target Platform**: Local CLI on Linux, macOS or Windows

**Project Type**: Python CLI (extends an existing single-package project; adds three small
modules and one new subcommand)

**Performance Goals**: Unchanged scale from `specs/002-mvp-import-reconcile` (a few thousand
rows per run, Principle IV); `bayes_cleanup.clean()`'s orphaned-from-registers check is the
most expensive new step (every surviving token checked against every existing transaction's
description) — measured this session against a real ~34,000-transaction book at roughly 8
seconds, acceptable for a CLI run and memoized once per run (research.md D-001), not once per
row.

**Constraints**: No real financial data in tests; this method never calls an external service
(research.md confirms Principle IX's "human in the loop" spirit still applies — anything the
margin does not clearly support is left for human review, same as a below-threshold AI
suggestion is today); no existing transaction or split is ever modified by this feature.

**Scale/Scope**: One local user, one book and one export run at a time, as today.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I Code Quality**: Pass — three new, small, single-purpose modules (`bayes_cleanup.py`,
  `bayes_classifier.py`, `bayes_accuracy.py`), each one concern, mirroring
  `transfer.py`/`rules.py`'s existing shape; the seven cleanup criteria are extracted to one
  place rather than existing in three (research.md D-001), directly serving DRY. `cli.py`
  orchestrates all three but implements none of them, consistent with every other subcommand.
- **II Testing**: Pass if `tests/test_bayes_cleanup.py`, `tests/test_bayes_classifier.py` and
  `tests/test_bayes_accuracy.py` gain positive and negative cases for every one of the seven
  cleanup criteria, the margin rule's four conditions individually (clear leader; tied;
  single-token-only; below the absolute floor), and `bayes-accuracy`'s leave-one-out
  adjustment, the declined/wrong/correct three-way outcome (F2 of the `/speckit-analyze`
  pass), and the Imbalance-originated/too-little-history cases; `tests/test_cli.py` covers
  only the subcommand's own argument wiring.
- **III CLI Consistency**: Pass — `--no-bayes-categorisation` follows `--allow-imbalance-
  adjustment`'s own precedent (a plain `store_true`, default-on behaviour it opts out of);
  `bayes-accuracy` follows `suggest-rules`'s precedent (its own subcommand, `--book` only,
  never touches the book); exit codes are unchanged (`contracts/cli.md`).
- **IV Proportionate Performance**: Pass — the orphaned-from-registers check is the one new
  cost with a non-trivial constant factor; it is already measured (~8s on a real book) and
  memoized once per run, not profiled further unless a real run proves noticeably slow.
- **V Security and Privacy**: Pass — no new output surface beyond the user's own account names
  and their own historical tokens (text they themselves categorised in GnuCash already); no
  AI service involved at all; `bayes-accuracy` is read-only and masks identifiers the same way
  every other command's output does.
- **VI Non-Destructive Changes**: Pass — this method only ever changes which account a brand-
  new transaction's balancing split lands in, exactly the same risk shape `--rules` already
  has; no existing transaction or split is read for modification.
- **VII Financial Data Accuracy**: Pass — every transaction this method routes remains exactly
  balanced (one real account, one balancing split, built by the already-generalised
  `_transaction_xml`); duplicate detection and reconciliation are unaffected (research.md
  D-010).
- **VIII Data Longevity**: Pass if round-trip tests prove a bayes-routed row's second split
  changes nothing else in either plain or gzip books, extending the existing proof.
- **IX Human in the Loop for AI**: Pass by interpretation, recorded explicitly here rather than
  assumed (`/speckit-analyze` F6): this principle's title and text govern AI-sourced
  suggestions specifically; this method calls no external service and is a deterministic
  function of the book's own data, so it falls outside the principle's literal scope. Its
  spirit is still honoured: anything the margin does not clearly support is left uncategorised
  for human review, exactly as a below-threshold AI suggestion would be; approved
  categorisations already become durable via `--rules` the same way AI approvals do. This
  reading is not a request to amend the constitution — it is recorded here so it is explicit,
  not silent.

No violation requires a Complexity Tracking entry.

**Post-design re-check**: `research.md` (D-001..D-010) and `data-model.md` confirm the design
adds exactly three new modules (`bayes_cleanup.py`, `bayes_classifier.py`, `bayes_accuracy.py`,
each its own module per the `/speckit-analyze` F1 fix) and one new subcommand, no change to
`duplicate.py`, `reconcile.py` or `transfer.py`, one extended dataclass
(`CategorisationOutcome`) and three new ones (`BayesMatch`, `RetrospectiveOutcome` and
`RetrospectiveReport`, the latter two now distinguishing a declined proposal from a wrong one
per the `/speckit-analyze` F2 fix); every gate above still passes as stated.

## UML Diagram Coverage

`spec.md`'s coverage table already covers this feature's use case, activity, state machine,
timing, sequence, conceptual class and object diagrams. This plan adds the design-level class
diagram `spec.md` deferred here, plus new component and package diagrams — unlike
`specs/003-imbalance-adjustment` (which reused spec 002's component/package diagrams
unchanged), this feature adds three new module boundaries (`bayes_cleanup.py`,
`bayes_classifier.py`, `bayes_accuracy.py`) those diagrams do not show. `bayes_accuracy.py` as
its own module, rather than folded into `cli.py`, was confirmed during `/speckit-analyze`
(finding F1) to keep every subcommand's logic out of `cli.py` itself, consistent with
`transfer.py`/`rules.py`/`bayes_cleanup.py`/`bayes_classifier.py` all being separate modules
`cli.py` only orchestrates.

| UML type | Status | Embedded in |
|---|---|---|
| Class (design-level) | [Used](diagrams/class-design.puml) | `data-model.md`. |
| Component | [Used](diagrams/component-modules.puml) | Below — extends `specs/004-transfers-and-rules`'s diagram with `bayes_cleanup`, `bayes_classifier` and `bayes_accuracy`. |
| Package | [Used](diagrams/package-modules.puml) | Below — extends `specs/004-transfers-and-rules`'s diagram the same way. |

The design-level class diagram itself is embedded once, in
[`data-model.md`](data-model.md#design-level-class-diagram), next to the types it shows — not
duplicated here, per `specs/002-mvp-import-reconcile`'s own precedent.

![Component diagram: adds bayes_cleanup, bayes_classifier and bayes_accuracy modules](diagrams/component-modules.svg)

*Component: three new module boundaries, `bayes_cleanup`, `bayes_classifier` and
`bayes_accuracy`, sit alongside the existing `transfer`/`rules`/`import_write` set; `cli.py`
orchestrates all of them, and `suggest_rules.py` is refactored to depend on `bayes_cleanup`
instead of its own partial copy of the cleanup criteria. Source:
[`diagrams/component-modules.puml`](diagrams/component-modules.puml).*

![Package diagram: source and test package boundaries, adds bayes_cleanup, bayes_classifier and bayes_accuracy](diagrams/package-modules.svg)

*Package: three new source packages (`bayes_cleanup`, `bayes_classifier`, `bayes_accuracy`)
and their matching test modules; none depends on a new third-party library. Source:
[`diagrams/package-modules.puml`](diagrams/package-modules.puml).*

## Project Structure

### Documentation (this feature)

```text
specs/006-bayes-token-classifier/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── cli.md
├── checklists/
│   └── requirements.md
├── diagrams/
│   ├── use-cases.puml / .svg
│   ├── activity-row-scoring.puml / .svg
│   ├── state-row-categorisation.puml / .svg
│   ├── timing-staleness-window.puml / .svg
│   ├── sequence-import-with-bayes.puml / .svg
│   ├── class-domain.puml / .svg
│   ├── object-row-example.puml / .svg
│   ├── class-design.puml / .svg
│   ├── component-modules.puml / .svg
│   └── package-modules.puml / .svg
└── tasks.md          # Phase 2 output (/speckit-tasks command — NOT created by /speckit-plan)
```

### Source Code (repository root)

```text
src/gnucash_importer/
├── cli.py              # new --no-bayes-categorisation flag and `bayes-accuracy` subcommand
│                        #   (thin wiring only — calls bayes_accuracy.evaluate(), same as it
│                        #   calls suggest_rules.suggest_rules() for suggest-rules);
│                        #   _categorise() gains a bayes_classifier call between rule_set.match()
│                        #   and the Imbalance fallback (FR-001, FR-005, FR-006); extends the
│                        #   dry-run preview with a "Bayes matches" section (FR-007)
├── models.py            # BayesMatch, RetrospectiveOutcome, RetrospectiveReport (research.md
│                        #   D-007; RetrospectiveOutcome/.Report's three-way outcome state per
│                        #   /speckit-analyze F2); CategorisationOutcome gains
│                        #   bayes_match: BayesMatch | None
├── bayes_cleanup.py     # NEW — clean(bayes, accounts, existing, as_of); the seven criteria,
│                        #   extracted from suggest_rules.py and scripts/clean_bayes.py (D-001)
├── bayes_classifier.py  # NEW — score_candidates(narrative, cleaned); classify(narrative, cleaned)
│                        #   -> BayesMatch | None (D-002, D-003, D-004)
├── bayes_accuracy.py    # NEW — evaluate(book) -> RetrospectiveReport; leave-one-out history
│                        #   per transaction (D-008), its own module per /speckit-analyze F1
│                        #   (not folded into cli.py), mirroring every other subcommand's shape
├── suggest_rules.py      # refactored: calls bayes_cleanup.clean() instead of its own
│                        #   _is_noise()/_resolve_targets() (gains the two recency criteria
│                        #   it never had)
├── book.py               # unchanged (load_bayes_data, load_existing_transactions already exist)
├── transfer.py           # unchanged (research.md D-010)
├── reconcile.py           # unchanged (research.md D-010)
└── duplicate.py           # unchanged

scripts/
└── clean_bayes.py        # unchanged behaviourally; may import bayes_cleanup's shared
                          #   threshold constants instead of its own copies, at the
                          #   implementer's discretion (D-001) — still a one-off, not wired
                          #   into import's own code path

tests/
├── test_bayes_cleanup.py     # NEW — all seven criteria, positive and negative cases
├── test_bayes_classifier.py  # NEW — scoring and all four margin conditions individually
├── test_bayes_accuracy.py    # NEW — evaluate()'s correct/wrong/declined/not-comparable
│                              #   outcomes, the leave-one-out adjustment (private to
│                              #   bayes_accuracy.py — /speckit-analyze finding F8/F10), and
│                              #   the too-little-history flag
├── test_cli.py                # extended: --no-bayes-categorisation wiring, preview extension,
│                              #   bayes-accuracy subcommand's own argument wiring only
├── test_suggest_rules.py      # extended: still produces identical suggestions after the
│                              #   bayes_cleanup refactor, plus the two new recency criteria
├── test_models.py             # extended: BayesMatch, RetrospectiveOutcome, RetrospectiveReport
└── fixtures/
    └── parser_book.py         # extended: a second token agreeing with COFFEE on one account
                                #   (quickstart.md Scenario 1), and enough existing-transaction
                                #   history for bayes-accuracy's tests
```

**Structure Decision**: Three new, small, single-purpose modules (`bayes_cleanup.py`,
`bayes_classifier.py`, `bayes_accuracy.py`), matching the one-concern-per-module convention
`transfer.py`/`rules.py` already set; `suggest_rules.py` becomes a consumer of
`bayes_cleanup.py` rather than duplicating it. `scripts/clean_bayes.py` remains a separate,
optional one-off utility (Clarifications Q4 only changed what `import` itself does, not
whether the script continues to exist).

## Complexity Tracking

*No entries: no Constitution Check item required justification.*
