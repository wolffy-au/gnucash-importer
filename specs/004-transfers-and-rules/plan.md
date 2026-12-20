# Implementation Plan: Transfer Pairing and Categorisation Rules

**Branch**: `004-transfers-and-rules` | **Date**: 2026-12-20 | **Spec**: [spec.md](./spec.md)

## Summary

Add two independent, additive behaviours to `import` (and so to `reconcile`, which reuses
`import`'s row classification, but needs no change of its own — research.md D-007/D-008):

1. **Transfer pairing** (`#17`): among the rows duplicate detection already classified `NEW`
   for this run, find pairs with exactly opposite amounts, in two different mapped accounts,
   dated within 3 days of each other, and write each pair as one transaction with a real split
   in each account instead of two separate `Imbalance` transactions. More than one equally
   valid candidate is reported as ambiguous, never guessed.
2. **Categorisation rules** (`#16`): a new, optional, user-owned TOML rules file
   (`--rules FILE`) maps a case-insensitive description substring to a target account; every
   rule's account is validated against the book before any row is categorised; the first
   matching rule (in file order) wins; a row matching nothing still posts to `Imbalance`.

Both are new, small, pure, book-free modules (`transfer.py`, `rules.py`) consumed by `cli.py`;
`import_write.py`'s existing transaction builder is generalised (one parameter) rather than
duplicated, and gains one new sibling builder for the two-real-account transfer case. Neither
`duplicate.py` nor `reconcile.py` changes.

## Technical Context

**Language/Version**: Python 3.12 (`>=3.12,<3.13`)

**Primary Dependencies**: `defusedxml` (unchanged, read-only book scan), stdlib `tomllib`
(rules file parsing, same library `parsers/formats.py` already uses for the formats file),
stdlib `decimal`/`datetime`, pytest

**Storage**: Plain or gzip GnuCash XML books and CSV exports; the new TOML rules file; no
database

**Testing**: pytest, pytest-cov, synthetic fixture books/exports/rules files (two mapped bank
accounts already in `tests/fixtures/parser_book.py` cover the transfer-pairing fixtures; the
rules fixtures need one more target account added to that same fixture book)

**Target Platform**: Local CLI on Linux, macOS or Windows

**Project Type**: Python CLI (extends an existing single-package project; adds two small
modules)

**Performance Goals**: Unchanged from `specs/002-mvp-import-reconcile`; pairing is one pass
over the `NEW` rows (expected: at most a few thousand per run, Principle IV), rule matching is
one pass per unpaired row against a short, user-maintained rule list

**Constraints**: No real financial data in tests; rules file is user-owned and git-ignored, the
same way a real book or export is; no existing transaction or split is ever modified by either
behaviour; every write stays behind the existing backup-then-atomic-replace step

**Scale/Scope**: One local user, one book and one export run at a time, as today; a rules file
with a modest number of rules (tens, not thousands)

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I Code Quality**: Pass — two new modules (`transfer.py`, `rules.py`), each one concern,
  mirroring `duplicate.py`'s/`reconcile.py`'s existing shape; `_transaction_xml`'s Imbalance
  parameter is renamed/widened rather than copy-pasted (research.md D-005), avoiding
  duplication.
- **II Testing**: Pass if `tests/test_transfer.py` and `tests/test_rules.py` gain positive and
  negative cases (unambiguous pair, ambiguous pair, no candidate, exact-amount boundary;
  matching rule, no matching rule, two matching rules, missing/placeholder target account,
  malformed TOML, absent file), and `tests/test_import_write.py` gains round-trip coverage for
  both the widened `_transaction_xml` and the new transfer-pair builder.
- **III CLI Consistency**: Pass — `--rules FILE` follows `--formats`'s own precedent exactly
  (optional, absent-is-fine, same error shape); transfer pairing needs no flag at all since it
  never changes behaviour riskily (research.md D-009); exit codes are unchanged (`contracts/cli.md`).
- **IV Proportionate Performance**: Pass — pairing and rule matching are both single passes
  over at most a few thousand rows; no new algorithmic complexity class.
- **V Security and Privacy**: Pass — no new output surface beyond what `--formats`/`--account`
  already show; account numbers and `online_id` stay masked to last 4 characters (FR-017); the
  rules file is excluded from git the same way the book and exports already are.
- **VI Non-Destructive Changes**: Pass — both behaviours only change which account a brand-new
  transaction's balancing split, or a transfer pair's second split, lands in. No existing
  transaction or split is read for modification by either; this is not the narrow
  `--allow-imbalance-adjustment` exception (spec 003) and does not touch it.
- **VII Financial Data Accuracy**: Pass — every transaction written (paired or rule-routed)
  remains exactly balanced (two splits, equal and opposite amounts); `reconcile.py`'s
  per-account math is unaffected, since it sums splits by account, not by transaction topology
  (research.md D-007); duplicate detection (bank id first, then amount/date/description) is
  unchanged and still runs before pairing (research.md D-001).
- **VIII Data Longevity**: Pass if round-trip tests prove every byte of an unrelated existing
  transaction/split is unchanged in both plain and gzip books, extending the existing proof to
  cover: a rule-routed row's second split, and a transfer pair's two real-account splits.
- **IX Human in the Loop for AI**: Pass — explicit rules are exactly what this principle asks
  for ("explicit rules take precedence over AI"); no AI involvement in this feature at all.

No violation requires a Complexity Tracking entry.

**Post-design re-check**: Unchanged — `research.md` (D-001..D-009) and `data-model.md` confirm
the design adds exactly two new modules, no change to `duplicate.py` or `reconcile.py`, one
widened parameter and one new builder in `import_write.py`, and four new/extended dataclasses
in `models.py` plus one new error type in `errors.py`; every gate above still passes as stated.

## UML Diagram Coverage

`spec.md`'s coverage table already covers this feature's use case, activity, state machine,
timing, sequence, conceptual class and object diagrams. This plan adds the design-level class
diagram spec.md deferred here, and — unlike `specs/003-imbalance-adjustment`, which reused
spec 002's component/package diagrams unchanged — new versions of both, since this feature
adds two module boundaries (`transfer.py`, `rules.py`) that spec 002's diagrams do not show.

| UML type | Status | Embedded in |
|---|---|---|
| Class (design-level) | [Used](diagrams/class-data-model.puml) | `data-model.md`. |
| Component | [Used](diagrams/component-modules.puml) | Below — extends `specs/002-mvp-import-reconcile`'s diagram with `transfer` and `rules`. |
| Package | [Used](diagrams/package-modules.puml) | Below — extends `specs/002-mvp-import-reconcile`'s diagram the same way. |

The design-level class diagram itself is embedded once, in
[`data-model.md`](data-model.md#design-level-class-diagram), next to the types it shows — not
duplicated here, per `specs/002-mvp-import-reconcile`'s own precedent.

![Component diagram: import, reconcile, transfer pairing and rules modules](diagrams/component-modules.svg)

*Component: two new module boundaries, `transfer` and `rules`, sit alongside the existing
`duplicate`/`reconcile`/`import_write` set; `cli.py` orchestrates all of them, and
`import_write` gains one widened parameter and one new builder rather than a new module.
Source: [`diagrams/component-modules.puml`](diagrams/component-modules.puml).*

![Package diagram: source and test package boundaries, adds transfer and rules](diagrams/package-modules.svg)

*Package: two new source packages (`transfer`, `rules`) and their matching test modules;
`rules` depends on stdlib `tomllib`, mirroring `parsers.formats`'s own dependency. Source:
[`diagrams/package-modules.puml`](diagrams/package-modules.puml).*

## Project Structure

### Documentation (this feature)

```text
specs/004-transfers-and-rules/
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
│   ├── ...spec.md's own 7 diagrams...
│   ├── class-data-model.puml / .svg
│   ├── component-modules.puml / .svg
│   └── package-modules.puml / .svg
└── tasks.md          # Phase 2 output (/speckit-tasks command — NOT created by /speckit-plan)
```

### Source Code (repository root)

```text
src/gnucash_importer/
├── cli.py            # new --rules option; orchestrates transfer.find_transfer_pairs() then
│                      #   rules.RuleSet.match() over unpaired rows; extends dry-run preview
│                      #   (FR-006, FR-013) and the summary count (FR-014)
├── models.py          # CategoryRule, CategorisationOutcome, TransferPair,
│                      #   TransferPairingResult (research.md D-006); ImportBatch gains
│                      #   transfer_pairs and categorisations
├── errors.py          # RulesFileError(DataError), parallel to FormatsFileError
├── transfer.py        # NEW — find_transfer_pairs(rows); pure, book-free (D-001, D-002)
├── rules.py           # NEW — RulesFile.load(path); validate_rules(raw, accounts); RuleSet.match()
│                      #   (D-003, D-004)
├── import_write.py    # _transaction_xml gains a counter_guid parameter (was imbalance_guid);
│                      #   new _transfer_transaction_xml(row_a, row_b, currency) (D-005);
│                      #   apply_batch() writes transfer_pairs and categorisations together
├── duplicate.py        # unchanged (D-001, D-007)
└── reconcile.py        # unchanged (D-007)

tests/
├── test_transfer.py        # NEW — pairing positive/negative cases
├── test_rules.py           # NEW — load/validate/match positive/negative cases
├── test_import_write.py    # extended: widened builder + new transfer-pair builder round-trip
├── test_cli.py              # extended: --rules wiring, preview/summary extensions
├── test_models.py           # extended: new dataclasses
├── test_errors.py           # extended: RulesFileError rendering
└── fixtures/
    ├── parser_book.py       # extended with one more mapped target account for rule fixtures
    └── (new) *-rules-*.toml  # synthetic rules files: valid, malformed, missing-account
```

**Structure Decision**: Two new, small, single-purpose modules (`transfer.py`, `rules.py`),
matching the one-concern-per-module convention `duplicate.py`/`reconcile.py` already set; every
other touched file is an additive, backward-compatible extension of its current shape, not a
restructuring.

## Complexity Tracking

*No entries: no Constitution Check item required justification.*
