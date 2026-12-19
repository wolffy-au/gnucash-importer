# Implementation Plan: MVP Import and Reconcile

**Branch**: `feature/002-mvp-import-reconcile` | **Date**: 2026-12-19 | **Spec**: [spec.md](./spec.md)

## Summary

Implement read-only duplicate detection and balance reconciliation, then add a guarded
`gnucash-importer import` command. A minimal, round-trip-proven text-splice writer (D-001:
not gnewcash) inserts new transactions and updates reconciled-state fields directly on
synthetic plain and gzip GnuCash books. Only newly classified rows are written; the other
side posts to Imbalance; no existing transaction is modified for import. Reconciliation
option B marks only tool-imported splits.

## Technical Context

**Language/Version**: Python 3.12 (`>=3.12,<3.13`)

**Primary Dependencies**: defusedxml, stdlib decimal/datetime/XML/TOML support, pytest

**Storage**: Plain or gzip GnuCash XML books and CSV exports; no database

**Testing**: pytest, pytest-cov, synthetic fixture books and exports

**Target Platform**: Local CLI on Linux, macOS or Windows

**Project Type**: Python CLI

**Performance Goals**: A few thousand export rows and a few hundred account splits remain interactive

**Constraints**: No real financial data; read-only default; apply requires backup and atomic replacement; account numbers are masked

**Scale/Scope**: One local user, one book and one export run at a time

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **VI Non-destructive**: pass if all writes are behind `--apply`, backed up, atomic and idempotent.
- **VII Accuracy**: pass if duplicate, balance and post-write reconciliation checks block unsafe writes.
- **VIII Longevity**: pass if round-trip tests prove unrelated book data is unchanged.
- **V Privacy**: pass if output and logs mask account numbers and never expose full account ids.
- **II Testing**: pass if synthetic positive and negative tests cover every write, duplicate and reconciliation boundary.

## UML Diagram Coverage

`spec.md`'s coverage table defers component and package diagrams to this plan; its conceptual
class diagram stays business-level, while the design-level class diagram lives in
[`data-model.md`](data-model.md#design-level-class-diagram) next to the types it shows.

| UML type | Status | Embedded in |
|---|---|---|
| Component | [Used](diagrams/component-modules.puml) | This file, below. |
| Package | [Used](diagrams/package-modules.puml) | This file, below. |
| Class (design-level) | [Used](diagrams/class-data-model.puml) | `data-model.md`. |

![Component diagram of the import and reconcile modules](diagrams/component-modules.svg)

*Component: the CLI coordinates parsing, account mapping, book reads, duplicate detection,
reconciliation and guarded writes; `book` reads through `defusedxml`, and `import_write` is a
minimal text-splice writer (D-001) with no gnewcash dependency. Source:
[`diagrams/component-modules.puml`](diagrams/component-modules.puml).*

![Package diagram of the source and test package boundaries](diagrams/package-modules.svg)

*Package: `src.gnucash_importer` depends only on external packages, never on `tests`; tests
depend on the application package and its synthetic fixtures. Source:
[`diagrams/package-modules.puml`](diagrams/package-modules.puml).*

## Project Structure

### Documentation (this feature)

```text
specs/002-mvp-import-reconcile/
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
└── tasks.md
```

### Source Code (repository root)

```text
src/gnucash_importer/
├── cli.py
├── book.py
├── models.py
├── duplicate.py
├── reconcile.py
├── import_write.py
├── errors.py
├── summary.py
└── mapping.py

tests/
├── test_duplicate.py
├── test_reconcile.py
├── test_import_write.py
├── test_book.py
└── fixtures/
```

**Structure Decision**: Keep the existing small-module layout and add separate modules for
duplicate detection, reconciliation and guarded XML writes.

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|-------------|----------------------------------------|
| Text-splice XML writer instead of a full tree-based writer | A minimal insertion at a known point, proven by round-trip tests, is enough for one balanced transaction and two reconciled-state fields; no fork or library dependency is needed (D-001, superseded from the original fork/patch plan) | A tree-based writer (gnewcash or a hand-rolled one) would need to re-serialize the whole book, risking whitespace/formatting drift across every untouched element, for capability this feature does not use |
| Narrow reconciled-state update | Issue 15 option B requires reconciled state only for tool-imported splits | Option A would amend the constitution and allow edits to existing hand-entered splits |
