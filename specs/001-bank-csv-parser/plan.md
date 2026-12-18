# Implementation Plan: Bank CSV Export Parser

**Branch**: `feature/001-bank-csv-parser` | **Date**: 2026-12-19 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `specs/001-bank-csv-parser/spec.md`

## Summary

Add a read-only `gnucash-importer read` command that loads export formats from a TOML formats
file, reads one or more bank CSV exports in one format, maps each account to a GnuCash account
(GnuCash's CSV account map, then the account code; unmapped accounts are skipped with a
warning), checks the running balance when the format has one, and prints a per-account
summary. Rows become neutral `ImportedTransaction` records for later features. The book's
accounts are read with a small streaming XML reader, because gnewcash 1.4.0 cannot load the
user's book ([research R1](research.md#r1-reading-accounts-from-the-gnucash-book)).

## Technical Context

**Language/Version**: Python 3.12 (`>=3.12,<3.13`)

**Primary Dependencies**: standard library (`csv`, `tomllib`, `decimal`, `gzip`, `argparse`,
`importlib.resources`); **new**: `defusedxml` (runtime) and `types-defusedxml` (lint group) for
safe XML parsing. `gnewcash` stays a dependency but is not used by this feature.

**Storage**: Files only: CSV exports (read), GnuCash XML book, plain or gzip (read), TOML
formats file (read). Nothing is written.

**Testing**: pytest + pytest-cov; synthetic fixtures: `tests/fixtures/parser-*.csv` and a
synthetic book generated at test time by `tests/fixtures/parser_book.py` (`.gnucash` files are
git-ignored everywhere); 100% line and branch coverage of the parser, mapping, summary and book modules (critical paths).

**Target Platform**: Linux devcontainer and Windows/macOS desktops with Python 3.12.

**Project Type**: Single-project CLI (`src/gnucash_importer`).

**Performance Goals**: A few thousand rows read and summarised in under 5 s excluding the book
(SC-005); measured book account read 0.37 s on the user's 65 MB (uncompressed) book.

**Constraints**: Read-only (FR-014); `Decimal` money; no full account numbers in any output
(FR-013); no bank named in code, docs, fixtures or the shipped formats file (FR-016); untrusted
input (constitution V).

**Scale/Scope**: ~500 rows and 8 accounts per export today; one format shipped; about 7 small
modules.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-checked after Phase 1 design: still passes.*

| Principle | Check | Result |
|---|---|---|
| I. Code quality | One concern per module (diagram below); frozen dataclasses; no magic numbers (column names live in the formats file) | Pass |
| II. Testing | Test-first for parsing, signs, mapping, balance chain; positive and negative cases per module; synthetic fixtures only | Pass |
| III. CLI consistency | One `read` subcommand; `file:line: field: message` errors; exit codes 0/2/3 from TECHNICAL.md ([contract](contracts/cli.md)) | Pass |
| IV. Proportionate performance | Plain stdlib; streaming book read only because it is also the simplest correct option | Pass |
| V. Security and privacy | defusedxml; CSV values never evaluated or passed to a shell; last 4 digits only; no AI calls in this feature | Pass |
| VI. Non-destructive | Every file opened read-only; SHA-256 unchanged test (SC-006) | Pass |
| VII. Financial accuracy | `Decimal` from strings; exact balance-chain check; legitimate identical rows kept (FR-010) | Pass |
| VIII. Longevity and interoperability | Neutral `ImportedTransaction`; formats are data, not code; book untouched | Pass |
| IX. Human in the loop for AI | Not applicable (no categorisation yet) | N/A |

## Design

![Component diagram of the feature's modules](diagrams/component-modules.svg)

*Component diagram: modules and their dependencies. `cli` orchestrates; `book` is the only module that reads the book; `models` and `errors` depend on nothing. Source: [`diagrams/component-modules.puml`](diagrams/component-modules.puml).*

Design classes, fields and relationships: [data-model.md](data-model.md), which embeds the
design class diagram.

- **Flow** (spec activity diagram): `cli` loads the `FormatRegistry` → reads each export with
  `csv_export` (format named or recognised per file) → checks one format across files → loads
  `BookAccounts` → `mapping` resolves each account value (CSV map, code, or the named account) →
  `summary` checks balance chains, builds records, summaries and skipped-account warnings →
  `cli` prints the result or all problems and exits 0/2/3.
- **Errors**: modules return problems instead of raising per row; `summary`/`cli` raise one
  `DataError` with all problems (FR-009). `FormatsFileError` and per-file header/format
  problems stop earlier, because nothing after them can be read. Before any of that, `cli`
  checks that every path given exists and opens; one that does not is a `UsageError` (exit 2,
  FR-015), so `book.py` and `formats.py` only raise for bad content.
- **Privacy**: `last4()` is the only function that sees a full account value, and it lives in
  `mapping`; records, summaries, problems and logs carry `last4` only (FR-013, SC-003). A test
  scans stdout, stderr and log records (at `DEBUG`) of every fixture run for the fixture
  account numbers.
- **No bank name** (FR-016): the test that guards it holds only SHA-256 hashes of lower-cased
  bank names, never the names, and hashes each word of the files it scans.
- **Packaging**: `formats.toml` sits inside the package, so Poetry puts it in the wheel with
  no extra setting (checked with `poetry build`); it is loaded with `importlib.resources`.

## Project Structure

### Documentation (this feature)

```text
specs/001-bank-csv-parser/
├── spec.md              # requirements, clarifications, behaviour diagrams
├── plan.md              # this file
├── research.md          # Phase 0 decisions (R1-R8)
├── data-model.md        # entities and validation order
├── quickstart.md        # end-to-end validation guide
├── contracts/
│   ├── cli.md           # `read` command: options, output, exit codes
│   └── formats-file.md  # TOML schema and errors
├── diagrams/            # .puml sources and rendered .svg (spec and plan)
├── checklists/requirements.md
└── tasks.md             # next: /speckit-tasks
```

### Source Code (repository root)

![Package diagram of source and test layout](diagrams/package-layout.svg)

*Package diagram: source modules and the test module that covers each. Source: [`diagrams/package-layout.puml`](diagrams/package-layout.puml).*

```text
src/gnucash_importer/
├── cli.py            # `read` subcommand, output, exit codes (extends existing stub)
├── models.py         # BookAccount, ImportedTransaction
├── errors.py         # Problem, ImporterError, UsageError, DataError, FormatsFileError, BookError
├── book.py           # load_book_accounts(): streaming, read-only, plain or gzip
├── mapping.py        # resolve account values; last4()
├── summary.py        # balance chains, records, AccountSummary, SkippedAccount, RunResult
├── formats.toml      # shipped default formats file (debit-credit-balance)
└── parsers/
    ├── __init__.py
    ├── formats.py    # ExportFormat, FormatRegistry: load, validate, recognise
    └── csv_export.py # read one export by its format -> ExportRow + problems

tests/
├── test_cli.py  test_models.py  test_errors.py  test_book.py
├── test_mapping.py  test_summary.py  test_formats.py  test_csv_export.py
└── fixtures/
    ├── parser-*.csv               # synthetic exports and defect cases (top level: .gitignore allows only tests/fixtures/*.csv)
    ├── parser-test-formats.toml   # adds a format with no account or balance column
    └── parser_book.py             # writes a synthetic gzip book (lots, CSV map, codes, placeholder)
```

**Structure Decision**: Single project, flat package as in `specs/TECHNICAL.md`, adding
`errors.py`, `mapping.py`, `summary.py` and `parsers/formats.py` as separate concerns. No
module shares a base file name with another (mypy). `book.py` keeps its role as the only module
that reads the book.

## UML Diagram Coverage (plan)

All 14 UML types were considered for the design. Behaviour is already specified by the
spec's diagrams; the plan adds structure.

| UML diagram | Kind | Used | Why |
|---|---|---|---|
| Component | Structure | [Yes](diagrams/component-modules.puml) | Module boundaries and dependency direction |
| Package | Structure | [Yes](diagrams/package-layout.puml) | Source and test file layout |
| Class | Structure | [Yes](diagrams/class-design.puml), in [data-model.md](data-model.md) | Design types, fields and relationships |
| Object | Structure | No | Mapping examples already in the spec's object diagram |
| Composite structure | Structure | No | No internal parts worth showing |
| Deployment | Structure | No | Single local CLI process |
| Profile | Structure | No | Only the standard `<<frozen>>` stereotype |
| Activity | Behaviour | No (spec) | Flow is the spec's activity diagram |
| Sequence | Behaviour | No (spec) | Spec's sequence diagram covers the run; module calls listed under Design |
| State machine | Behaviour | Spec's, also embedded in [data-model.md](data-model.md) | Account-resolution state machine maps 1:1 to `MappingOutcome` |
| Timing | Behaviour | No (spec) | Spec's balance-chain timing diagram |
| Use case | Behaviour | No (spec) | Spec's use-case diagram |
| Communication | Behaviour | No | Adds nothing over the component diagram |
| Interaction overview | Behaviour | No | One interaction |

## Complexity Tracking

| Deviation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| Book accounts read with our own streaming XML reader, not gnewcash (TECHNICAL.md names gnewcash for book access) | gnewcash 1.4.0, the newest release, cannot load the user's book: it misreads `<lot:id>` inside accounts with lots as the account id ([R1](research.md#r1-reading-accounts-from-the-gnucash-book)) | Using gnewcash fails outright on real data; patching it upstream is right for the write path but should not block a read-only parser |
| New runtime dependency `defusedxml` | Safe XML parsing (no entity expansion), required by ruff `S` rules | stdlib `xml.etree` has unsafe defaults for files we do not control |

**Risk carried forward**: the write-path feature assumes gnewcash for writing and round-trip
fidelity (constitution VIII, TECHNICAL.md). That assumption now needs re-evaluation before the
write path is specified: fix or fork gnewcash, or write our own minimal writer, and prove
round-trip on a synthetic book with lots.
