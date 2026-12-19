# gnucash-importer Constitution

## Detailed References

- [`specs/TECHNICAL.md`](../../specs/TECHNICAL.md): implementation standards, patterns and tooling.
- [`AGENTS.md`](../../AGENTS.md): commands, hard rules and conventions for developing here.
- [`SECURITY.md`](../../SECURITY.md) and [`RELEASE.md`](../../RELEASE.md): vulnerability policy and release process.

## Core Principles

### I. Code Quality (Clarity over Cleverness)

Code is modular, readable and self-documenting, with a clear purpose per function and
minimal side effects. No magic numbers; descriptive names; keep functions small; DRY.

- **Rationale**: This tool will be maintained by one person in spare time; clarity is what
  keeps it maintainable.

### II. Testing Standards (Verified Correctness)

Automated tests are non-negotiable, with positive and negative cases for every module.
Core logic (parsing, amounts, duplicate detection, categorisation thresholds,
reconciliation, book writes) is developed test-first.

- **Rules**: Tests are isolated, reproducible and use synthetic data only. Network calls
  are mocked at the boundary. Critical paths are fully covered; the CI floor is 80%.
- **Rationale**: Tests are the only protection a hand-edited ledger has against regressions.

### III. CLI Consistency (Predictable Interface)

Commands, flags and output follow one consistent structure. Errors are actionable: they name
the file, row and field, and say what to do next. Exit codes are meaningful and documented.

### IV. Proportionate Performance

The workload is a few thousand rows per run. Prefer simple, correct algorithms; avoid
premature optimisation. Profile only if a real run is noticeably slow.

### V. Security and Privacy (Proactive Defence)

Bank data is sensitive. Never commit real exports, books or secrets. Validate and treat all
input files as untrusted. Only transaction descriptions and candidate account names may be
sent to the AI service, after the user has seen the payload; account numbers, balances and
the book itself are never sent. Follow OWASP, CWE and CERT secure-coding guidance where
applicable.

### VI. Non-Destructive Changes (Predictable Writes)

The tool never silently changes data. Writes are dry-run by default; applying requires an
explicit flag; the book is backed up first; existing transactions are never modified;
a failed run leaves the book untouched. Every written transaction is traceable to the
batch that produced it.

### VII. Financial Data Accuracy (The Foundation of Trust)

Amounts are `Decimal`, never `float`. Double-entry balance is preserved for every
transaction written. After import, balances are reconciled against the bank's statement
figures, and by default a mismatch blocks the write with a non-zero exit code and no
change to the book. Duplicates are detected by amount, date and description (or the bank's
transaction id), compared against the book as well as the batch, without dropping
legitimate repeat purchases.

A mismatch the proposed import would introduce MAY instead be resolved with an explicit,
per-run opt-in flag (e.g. `--allow-imbalance-adjustment`) rather than blocking. When that
flag is given, the tool posts one adjusting transaction per still-mismatched account: one
split in that account for exactly the introduced difference, offset by a split in an
Imbalance account, dated at the export's final date. The adjusting transaction's
description MUST mark it as needing manual review (e.g. "Import adjustment - needs review:
reconciliation mismatch of <amount>") and MUST be reported prominently in the CLI output,
both in preview and after a successful apply, so the real cause can still be found and
fixed later. Without the flag, behaviour is unchanged: the mismatch blocks `--apply`.

This escape hatch does not relax Principle VI: the adjusting transaction is still an
explicit, traceable write to the batch that produced it, never a silent one, and it never
modifies or hides an existing transaction.

### VIII. Data Longevity and Interoperability (Preserving Financial History)

The `.gnucash` book is the user's long-lived record and the tool is a guest in it. Everything
the import does not touch must be preserved exactly, in both plain and compressed form.
Round-trip fidelity is tested. Bank formats are parsed into a neutral record, so adding
another bank does not touch the write path.

### IX. Human in the Loop for AI

AI suggestions are advice, never authority. Explicit rules take precedence over AI. Each
suggestion carries a confidence score; anything below the threshold, and anything new, is
approved or edited by the user before it is written. Approved choices become rules so the
AI is needed less over time.

## Development Workflow

1. **Specify**: requirements and user stories in a feature spec (`speckit-specify`).
2. **Plan**: technical approach and tasks (`speckit-plan`, `speckit-tasks`).
3. **Implement**: red-green-refactor (`speckit-implement`).
4. **Verify**: pass every quality gate below before merging.

## Quality Gates

- **Lint and types**: `ruff check`, `ruff format`, `mypy --strict` clean.
- **Tests**: full suite passes, coverage at or above the floor, no real financial data tracked.
- **Security**: `pip-audit` clean; Snyk and SonarQube clean when run locally.
- **Commits**: Conventional Commits, enforced by hook.
- **Documentation**: README, specs and docstrings updated with the change.
- **Constitution check**: the change is reviewed against these principles.

## Governance

- **Amendments**: by PR, explaining how the change improves the project.
- **Versioning**: semantic versioning of this document.
- **Compliance**: deviations are justified in the relevant `plan.md` complexity tracking.

**Version**: 1.1.0 | **Ratified**: 2026-12-19 | **Last Amended**: 2026-12-19
