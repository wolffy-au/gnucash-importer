# Quickstart: MVP Import and Reconcile

## Prerequisites

- Python 3.12 and Poetry dependencies installed (`poetry install --all-groups`).
- No real financial data in the worktree: every book and export below is generated or
  written by hand, synthetic, and git-ignored once created.

## Set up a scratch book and export

GnuCash books are never committed as static files (`.gnucash` is git-ignored); generate one
from the same synthetic fixture the test suite uses, into a scratch folder of your own:

```sh
mkdir -p /tmp/gnucash-importer-quickstart
PYTHONPATH=tests poetry run python -c "
from pathlib import Path
from fixtures.parser_book import write_book
write_book(Path('/tmp/gnucash-importer-quickstart/book.gnucash'), gzip=False)
"
```

This book has an "Opening balance" transaction on `Assets:Bank:Everyday` (2026-11-01, AUD
100.00) and an empty `Liabilities:Home Loan` account with no existing transactions — enough
to exercise duplicate detection, reconciliation and reconciled marking below.

## Duplicate detection

```sh
cat > /tmp/gnucash-importer-quickstart/dupes.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,20/11/2026,Groceries,25.00,,1175.00,,
000111222333,02/11/2026,Totally Different Narrative,,100.00,1200.00,,
000111222333,01/11/2026,Opening balance,,100.00,1100.00,,
EOF
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart/dupes.csv \
  --book /tmp/gnucash-importer-quickstart/book.gnucash
```

Expected: `NEW: 1`, `DUPLICATE: 1`, `POSSIBLE_DUPLICATE: 1` are shown; the possible duplicate
is printed with its source file and line; nothing is written (no `--apply`). Here the bank
has a transaction the book does not have yet, so reconciliation also reports a mismatch and
exit code is `4` — resolved below by accepting or rejecting that possible duplicate.

## Reconciliation

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart/dupes.csv \
  --book /tmp/gnucash-importer-quickstart/book.gnucash
```

Expected: each mapped account's `AGREE`/`MISMATCH`/`UNAVAILABLE` status, difference, and (when
the import does not fully explain an existing gap) a preexisting-vs-introduced breakdown are
printed. A mismatch the import would introduce returns exit code `4` and no write is attempted.

## Apply with an accepted possible duplicate

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart/dupes.csv \
  --book /tmp/gnucash-importer-quickstart/book.gnucash \
  --accept-possible-duplicate /tmp/gnucash-importer-quickstart/dupes.csv:3 \
  --apply
```

Expected: only the possible duplicate at that exact source file and line is included in the
apply set; every other possible duplicate from the run would still be excluded. Accepting it
here also brings the account's own `introduced_difference` to zero (FR-011), so the run exits
`0`, backs up the book, and writes the two new transactions.

## Apply a clean new row

```sh
cat > /tmp/gnucash-importer-quickstart/loan.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000999000111,10/11/2026,Payment,50.00,,-50.00,,SER1
EOF
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart/loan.csv \
  --book /tmp/gnucash-importer-quickstart/book.gnucash --apply
```

Expected: `Liabilities:Home Loan` has no prior transactions, so this new row reconciles
exactly; the run exits `0`, backs up the book, and writes one balanced transaction with
`online_id` `SER1` on its `Liabilities:Home Loan` split.

## Reconcile matched splits

```sh
poetry run gnucash-importer reconcile /tmp/gnucash-importer-quickstart/loan.csv \
  --book /tmp/gnucash-importer-quickstart/book.gnucash --apply
```

Expected: the split just written (matched by its `online_id`) is proposed and, with
`--apply`, marked reconciled; option B never touches a hand-entered split such as the book's
own "Opening balance" transaction on `Assets:Bank:Everyday`.
