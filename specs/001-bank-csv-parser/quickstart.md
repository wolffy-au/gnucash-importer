# Quickstart: validating the bank CSV export parser

Runnable checks that prove feature 001 works end to end. Behaviour details live in
[contracts/cli.md](contracts/cli.md) and [contracts/formats-file.md](contracts/formats-file.md);
entities in [data-model.md](data-model.md).

## Prerequisites

```bash
poetry install --all-groups
```

Synthetic fixtures (committed, no real data) in `tests/fixtures/`: `parser-all-accounts.csv`,
`parser-single-account.csv`, `parser-single-account-2.csv`, `parser-header-only.csv`,
`parser-unmapped.csv`, `parser-defect-*.csv`, `parser-no-account-no-balance.csv`,
`parser-unknown-header.csv`, `parser-test-formats.toml` (adds a format with no account or
balance column) and `parser-formats-invalid-*.toml`. `.gnucash` files
are git-ignored, so the synthetic book (gzip XML with lots, a CSV account map entry, codes with
separators, a suffix-only code and a placeholder) is generated:

```bash
PYTHONPATH=tests poetry run python -c "
from pathlib import Path
from fixtures.parser_book import write_book
write_book(Path('/tmp/parser-book.gnucash'), gzip=True)
"
```

## 1. Automated suite

```bash
poetry run pytest tests/ -q
```

Expected: all tests pass; coverage of `parsers/`, `mapping`, `summary`, `book` is 100% of
lines and branches (critical path, TECHNICAL.md).

## 2. Happy path (US1)

```bash
poetry run gnucash-importer read tests/fixtures/parser-all-accounts.csv \
  --book /tmp/parser-book.gnucash
echo "exit $?"
```

Expected: `Format: debit-credit-balance (1 file)`, one summary line for each of the three
mapped accounts with `…NNNN`, counts, dates, opening and closing balances; `exit 0`.
`sha256sum` of the book and export are unchanged (SC-006). For the skipped-account warning
(FR-023), run the same command on `tests/fixtures/parser-unmapped.csv`.

## 3. Several files (US3, FR-002)

```bash
poetry run gnucash-importer read tests/fixtures/parser-single-account.csv \
  tests/fixtures/parser-single-account-2.csv --book /tmp/parser-book.gnucash
```

Expected: both accounts in one summary; `exit 0`. Passing `parser-all-accounts.csv` twice
gives a data error for each repeated account, naming it and both files; `exit 3`.

## 4. Defects (US2)

```bash
for f in tests/fixtures/parser-defect-*.csv; do
  poetry run gnucash-importer read "$f" --book /tmp/parser-book.gnucash; echo "exit $?"
done
```

Expected: each prints `file:line: field: message` lines on stderr and `exit 3`; no output line
contains a full account number (SC-003).

## 5. Formats (US4)

```bash
# second format, defined only in a test formats file, needs a named account
poetry run gnucash-importer read tests/fixtures/parser-no-account-no-balance.csv \
  --book /tmp/parser-book.gnucash \
  --formats tests/fixtures/parser-test-formats.toml --account "Assets:Bank:Everyday"
# unknown header
poetry run gnucash-importer read tests/fixtures/parser-unknown-header.csv \
  --book /tmp/parser-book.gnucash
```

Expected: the first succeeds with `n/a` balances (`exit 0`); without `--account` it is a data
error (`exit 3`). The second is a data error listing supported formats (`exit 3`).

## 6. Optional: your real data (local only)

```bash
poetry run gnucash-importer read data/Sample-Data_export_19122026.csv --book data/Sample-Home.gnucash
```

Expected: 8 accounts summarised, closing balances equal to each account's newest Balance
value, `exit 0`. `data/` is git-ignored; never copy its contents into tests.
