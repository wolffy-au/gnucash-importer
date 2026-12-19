# Quickstart: MVP Import and Reconcile

## Prerequisites

- Python 3.12 and Poetry dependencies installed.
- Synthetic GnuCash books and synthetic CSV exports in `tests/fixtures/`.
- No real financial data in the worktree.

## Duplicate detection

```sh
poetry run gnucash-importer import tests/fixtures/reconcile-all-accounts.csv \
  --book tests/fixtures/reconcile-book.gnucash
```

Expected: new and duplicate counts are shown per account; no possible duplicate is silently
written or marked.

## Reconciliation

```sh
poetry run gnucash-importer import tests/fixtures/reconcile-all-accounts.csv \
  --book tests/fixtures/reconcile-book.gnucash
```

Expected: opening, closing and difference are reported for each mapped account. A mismatch
returns exit code 4 and no write is attempted.

## Apply

```sh
poetry run gnucash-importer import tests/fixtures/reconcile-all-accounts.csv \
  --book tests/fixtures/reconcile-book.gnucash --apply
```

Expected: only with valid reconciliation and no lock is a backup created and the book replaced
atomically. Re-running adds no transactions.

## Apply with an accepted possible duplicate

```sh
poetry run gnucash-importer import tests/fixtures/reconcile-all-accounts.csv \
  --book tests/fixtures/reconcile-book.gnucash \
  --accept-possible-duplicate tests/fixtures/reconcile-all-accounts.csv:7 \
  --apply
```

Expected: only the possible duplicate at that exact source file and line is included in the
apply set; every other possible duplicate from the run is still excluded.

## Reconcile matched splits

```sh
poetry run gnucash-importer reconcile tests/fixtures/reconcile-all-accounts.csv \
  --book tests/fixtures/reconcile-book.gnucash
```

Expected: only tool-imported matched splits are proposed; option B does not modify existing
hand-entered splits.
