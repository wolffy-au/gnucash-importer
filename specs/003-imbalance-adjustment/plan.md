# Implementation Plan: Opt-In Split Correction for Identified Reconciliation Mismatches

**Branch**: `feature/003-imbalance-adjustment` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

Add one new duplicate-classification tier, `AMOUNT_MISMATCH` (an incoming row matching an
existing, `online_id`-free split's account, date window and exact description, but not its
amount), and one opt-in flag, `--allow-imbalance-adjustment`. Without the flag, behaviour is
unchanged from `specs/002-mvp-import-reconcile`: an `AMOUNT_MISMATCH` row is reported but not
written, and a resulting reconciliation mismatch still blocks `--apply`. With the flag, every
`AMOUNT_MISMATCH` row is resolved by rewriting its matched split's amount in place and adding
one new, review-flagged split to the same transaction in Imbalance — the same text-splice
technique `mark_imported_reconciled` already uses to touch an existing split, extended to also
insert one new `<trn:split>`. No new source module, no change to `reconcile.py`'s math: a
correction changes what the book already contains before reconciliation runs, so
reconciliation only ever sees a (possibly) different, but unmodified, book.

## Technical Context

**Language/Version**: Python 3.12 (`>=3.12,<3.13`)

**Primary Dependencies**: defusedxml (read-only account/transaction scan), stdlib `re` (the
existing text-splice technique), `decimal`, pytest

**Storage**: Plain or gzip GnuCash XML books and CSV exports; no database

**Testing**: pytest, pytest-cov, synthetic fixture books and exports (one hand-entered split
with a wrong amount, matched by a same-day, same-description incoming row)

**Target Platform**: Local CLI on Linux, macOS or Windows

**Project Type**: Python CLI (extends an existing single-package project; no new module)

**Performance Goals**: Unchanged from `specs/002-mvp-import-reconcile`; correction adds one
extra regex pass per `AMOUNT_MISMATCH` row, not a new scan of the book

**Constraints**: No real financial data in tests; corrections only run behind `--apply
--allow-imbalance-adjustment`; every write (correction or new row) stays behind the existing
backup-then-atomic-replace step; a split with an `online_id` is never a candidate

**Scale/Scope**: One local user, one book and one export run at a time, as today

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **VI Non-destructive**: Pass — the opt-in exception this feature implements is Principle
  VI's own narrow exception (v1.2.0): only an identified `AMOUNT_MISMATCH` split's amount is
  corrected, with exactly one new review-flagged Imbalance split, never any other field.
- **VII Accuracy**: Pass — double-entry balance is preserved (the new split exactly offsets
  the correction); every correction is reported in preview and in the success summary; an
  unidentified mismatch still blocks `--apply`.
- **VIII Longevity**: Pass if round-trip tests prove every byte outside the one corrected
  `<split:value>`/`<split:quantity>` pair and the one new `<trn:split>` is unchanged, in both
  plain and gzip books — the same proof `mark_imported_reconciled`'s tests already give for
  reconciled-state edits, extended to this new field.
- **V Privacy**: Pass — no new output surface; corrections are reported the same
  masked-account way existing duplicate/reconciliation output already is.
- **II Testing**: Pass if `tests/test_duplicate.py` and `tests/test_import_write.py` gain
  positive (candidate found, corrected, balanced) and negative (no `online_id`-free match,
  split already has `online_id`, flag omitted, no candidates with flag given) cases.

No violation requires a Complexity Tracking entry: this feature reuses `duplicate.py`'s
existing matching loop and `import_write.py`'s existing text-splice technique, and leaves
`reconcile.py` untouched.

**Post-design re-check**: Unchanged — `research.md` (D-001..D-005) and `data-model.md` confirm
the design adds no new module, no `reconcile.py` logic, and exactly two new dataclass fields
(`DuplicateResult.matched_transaction_guid`, `ImportBatch.corrections` for FR-007
traceability); every gate above still passes as stated.

## UML Diagram Coverage

`spec.md`'s coverage table already covers this feature's use case, activity, state machine,
sequence, conceptual class and object diagrams. The one diagram this plan adds is the
design-level class diagram spec.md deferred here, per `specs/002-mvp-import-reconcile`'s own
precedent of keeping design-level types in `data-model.md` rather than `spec.md`.

| UML type | Status | Embedded in |
|---|---|---|
| Class (design-level) | [Used](diagrams/class-data-model.puml) | `data-model.md`. |
| Component | Unchanged (see 002) | Below — `specs/002-mvp-import-reconcile`'s own diagram, not redrawn. |
| Package | Unchanged (see 002) | Below — `specs/002-mvp-import-reconcile`'s own diagram, not redrawn. |

![Design-level class diagram of the extended duplicate/write types](diagrams/class-data-model.svg)

*Design: the three extensions (`DuplicateClassification.AMOUNT_MISMATCH`,
`DuplicateResult.matched_transaction_guid`, `ImportBatch.corrections`) and the one new
function, `correct_amount_mismatches`, against the unchanged existing types. Source:
[`diagrams/class-data-model.puml`](diagrams/class-data-model.puml).*

![Component diagram, unchanged from spec 002](../002-mvp-import-reconcile/diagrams/component-modules.svg)

*Component: no new module boundary — this feature's additive changes to `models`,
`duplicate`, `import_write` and `cli` all sit inside the same module boundaries
`specs/002-mvp-import-reconcile` already drew. Source:
[`specs/002-mvp-import-reconcile/diagrams/component-modules.puml`](../002-mvp-import-reconcile/diagrams/component-modules.puml).*

![Package diagram, unchanged from spec 002](../002-mvp-import-reconcile/diagrams/package-modules.svg)

*Package: no new source package. Source:
[`specs/002-mvp-import-reconcile/diagrams/package-modules.puml`](../002-mvp-import-reconcile/diagrams/package-modules.puml).*

## Project Structure

### Documentation (this feature)

```text
specs/003-imbalance-adjustment/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── cli.md
└── tasks.md
```

### Source Code (repository root)

```text
src/gnucash_importer/
├── cli.py            # wires --allow-imbalance-adjustment through; reports corrections
├── models.py         # DuplicateClassification.AMOUNT_MISMATCH; DuplicateResult gains the
│                      #   matched transaction's guid (research.md D-002); ImportBatch gains
│                      #   corrections for FR-007 traceability (research.md D-005)
├── duplicate.py       # one new matching branch in _classify_row, consuming the matched split
├── import_write.py    # one new function: correct a split's amount, append one Imbalance
│                      #   split to its transaction (research.md D-003)
└── reconcile.py       # unchanged (research.md D-001)

tests/
├── test_duplicate.py       # AMOUNT_MISMATCH positive/negative cases
├── test_import_write.py   # correction round-trip, both plain and gzip
├── test_cli.py             # flag wiring, preview/success reporting
└── fixtures/                # extends existing synthetic fixtures, no new real data
```

**Structure Decision**: No new module or package. The feature is three small, additive
changes inside the existing `models.py`/`duplicate.py`/`import_write.py`/`cli.py` quartet,
matching `specs/002-mvp-import-reconcile`'s own layout.

## Complexity Tracking

*No entries: no Constitution Check item required justification.*
