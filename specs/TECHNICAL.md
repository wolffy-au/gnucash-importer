# Technical Specifications and Guidelines

Implementation-level standards for `gnucash-importer`. These complement the principles in
[`.specify/memory/constitution.md`](../.specify/memory/constitution.md) and the commands and
hard rules in [`AGENTS.md`](../AGENTS.md). Where a standard is enforced by a tool
(ruff, mypy, commitizen), the tool's configuration in `pyproject.toml` is authoritative and
this document does not restate it.

## Code Style

- Formatting and import order: `ruff format` / `ruff check` (line length 100). Do not hand-format.
- Naming: `snake_case` functions, variables and modules; `PascalCase` classes; `UPPER_CASE`
  constants. No single-character names except loop counters. Enforced by ruff `N`.
- Docstrings: Google style on every public function, class and module. Comment *why*, not
  *what*, and update comments when code changes.
- Types: full annotations, `mypy --strict` clean. Use native generics (`list[str]`,
  `dict[str, int]`, `X | None`) rather than `typing.List`, `Dict`, `Optional`.
- Use GnuCash's vocabulary (account, transaction, split, commodity) in code and docs.

## Money and Dates

- **Money is `decimal.Decimal`, never `float`.** Parse amounts from strings; never round-trip
  through float. Compare amounts exactly. Sign conventions (debit/credit, card vs deposit
  account) are decided once in the parser and covered by tests.
- Bank dates are plain calendar dates (`datetime.date`); do not attach or convert time zones.
  Confirm how gnewcash stores dates before writing, and cover it with a test.

## File Structure

- Flat package `src/gnucash_importer/`: `cli`, `parsers/`, `categorize`, `dedupe`, `book`,
  `review`, `models`. Descriptive `snake_case` file names; no two modules under `src/` share a
  base file name (mypy reports duplicates).
- One concern per module. `book.py` is the only module that touches gnewcash; parsers,
  categorisation and dedupe work on plain `models` records and are testable without a book.
- Avoid circular imports: shared types go in a lower-level module (`models`), not in either
  side of the cycle.
- Dataclass fields without defaults come before fields with defaults. Prefer
  `@dataclass(frozen=True, slots=True)` for records.

## Testing

- One `tests/test_<module>.py` per production module, with **positive and negative cases**
  and descriptive names (`test_<behaviour>_<condition>`).
- Test fixtures are **synthetic**. Never commit real exports or books (see `AGENTS.md`).
- Write the failing test first for core logic: parsing, signs and amounts, duplicate
  grouping, categorisation thresholds, reconciliation and the write path.
- Coverage gate is 80% in CI; treat it as a floor, not a goal. Critical paths (parser,
  dedupe, book writes, reconciliation) should be fully covered.
- Mock the AI client at its boundary; tests never make network calls.

### Book round-trip testing

The write path must leave everything the import did not touch unchanged. Using small
synthetic books in `tests/fixtures/`:

1. Load a book, save it unchanged, reload: accounts, transactions, splits, prices, scheduled
   transactions and unknown elements are identical.
2. Import a batch, save, reload: only the expected new transactions exist; existing ones are
   byte-for-byte equivalent after normalisation.
3. Re-run the same import on the result: nothing is added (idempotency, via duplicate
   detection).
4. Cover both plain and gzip-compressed books, and descriptions with Unicode, quotes and
   XML-special characters.
5. A failed or aborted run leaves the original file untouched, and the backup restores it.

## Duplicate Detection

- Group by `(amount, date, normalised description)`; use the bank's transaction id when the
  export has one.
- Matching is **count-aware**: if the book holds N matching entries and the batch M, only
  the first N of the M are duplicates. Legitimate repeat purchases are not dropped.
- Compare the batch against the target account in the book as well as within the batch.

## Error Management

- Define domain exceptions (for example `ParseError`, `ReconciliationError`, `BookError`)
  deriving from a single base; never raise or catch bare `Exception` in application code.
- Validate input at the boundary (CSV rows, CLI options) and fail with an actionable message
  naming the file, row and field. No silent skipping of malformed rows.
- CLI exit codes: `0` success, `1` unexpected error, `2` usage error, `3` data/validation
  error, `4` reconciliation mismatch. Nothing is written when a gate fails.

## Logging

- Use the `logging` module with standard levels; no `print` outside the CLI's user output.
- **Never log transaction descriptions, amounts, account names or file contents above
  `DEBUG`**, and never log what is sent to the AI service. Counts and row numbers are fine.

## Security and Privacy

- Read secrets (API keys, `SNYK_TOKEN`) from the environment or the gitignored `.env`;
  never commit them or write them to logs.
- Only transaction descriptions and candidate account names are sent to the AI service,
  after the user has seen the payload. Strip account numbers and card numbers from
  descriptions before sending.
- Treat CSV content as untrusted: no `eval`, no shell calls built from field values, and
  resolve and check output paths before writing.
- Dependency and code scanning: `pip-audit` (CI), Snyk and SonarQube (local), Dependabot.

## Version Control

- Conventional Commits in the imperative mood, enforced by commitizen and
  `scripts/check_commit_messages.py`; ruleset in
  `.claude/skills/commit-message/references/standard.md`. Small, focused commits.
- `cz bump --changelog` owns versions, `CHANGELOG.md` and tags. Never edit them by hand.
- `poetry.lock` is never updated by a gate; run `poetry lock` deliberately.

## Tooling

- Dependencies: **Poetry only** (`uv` is used solely to install the Specify CLI).
  `pyproject.toml` follows PEP 621.
- Testing: `pytest`, `pytest-cov`. Lint/format: `ruff`. Types: `mypy`.
- Diagrams: PlantUML (C4-PlantUML for architecture), structural focus.
- Shell scripts: `set -euo pipefail`, explicit error messages, helper functions such as
  `run_command` for repeated steps.

## Specification Practice

Feature work follows Spec Kit (`speckit-specify` → `plan` → `tasks` → `implement`) against
the constitution. Requirements get stable IDs (`FR-001`, `SC-001`), must be measurable, and
map to tasks and tests in `tasks.md`; run `speckit-analyze` before implementing.
