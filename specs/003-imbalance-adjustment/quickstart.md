# Quickstart: Opt-In Split Correction

## Prerequisites

- Python 3.12 and Poetry dependencies installed (`poetry install --all-groups`).
- No real financial data in the worktree: every book and export below is generated or
  written by hand, synthetic, and git-ignored once created.
- Read `specs/002-mvp-import-reconcile/quickstart.md` first for the base `import` workflow
  this feature extends; only the new flag's behaviour is covered here.

## Set up a scratch book with a wrong-amount hand-entered transaction

```sh
mkdir -p /tmp/gnucash-importer-quickstart-003
PYTHONPATH=tests poetry run python -c "
from pathlib import Path
from fixtures.parser_book import write_book
write_book(Path('/tmp/gnucash-importer-quickstart-003/book.gnucash'), gzip=False)
"
```

This reuses the same synthetic fixture as `specs/002-mvp-import-reconcile/quickstart.md`: an
"Opening balance" transaction on `Assets:Bank:Everyday` dated 2026-11-01 for AUD 100.00, with
no `online_id` (hand-entered). The CSV row below describes the same real-world transaction,
but with the bank's actual amount, AUD 99.50 — a typo'd entry, same shape as the motivating
case this feature was designed for.

```sh
cat > /tmp/gnucash-importer-quickstart-003/mismatch.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,01/11/2026,Opening balance,,99.50,1099.50,,
EOF
```

## Preview: the candidate is reported, nothing is written

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-003/mismatch.csv \
  --book /tmp/gnucash-importer-quickstart-003/book.gnucash
```

Expected: `AMOUNT_MISMATCH: 1` is shown, with the account, old amount (100.00) and new amount
(99.50) named (FR-009). No write is attempted (no `--apply`). The account's reconciliation
reports a mismatch (exit code `4`), since nothing has corrected it yet.

## Apply without the flag: unchanged from spec 002

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-003/mismatch.csv \
  --book /tmp/gnucash-importer-quickstart-003/book.gnucash --apply
```

Expected: the run fails with exit code `4`; the book is byte-for-byte unchanged (FR-002,
same as `specs/002-mvp-import-reconcile` FR-011).

## Apply with `--allow-imbalance-adjustment`: the split is corrected

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-003/mismatch.csv \
  --book /tmp/gnucash-importer-quickstart-003/book.gnucash \
  --apply --allow-imbalance-adjustment
```

Expected:

- Exit code `0`.
- The final line names the corrected account, old amount (100.00) and new amount (99.50),
  alongside the normal "Wrote 0 transaction(s)" count — the incoming row itself is never
  written separately (FR-004c, FR-010).
- Opening the book (`poetry run gnucash-importer read ... --book
  /tmp/gnucash-importer-quickstart-003/book.gnucash`, or GnuCash itself) shows the "Opening
  balance" transaction's `Assets:Bank:Everyday` split now at 99.50, one new split in Imbalance
  for -0.50 whose memo reads "Import adjustment - needs review: corrected from 100.00 to
  99.50", and every other field of that transaction unchanged (FR-005, SC-004).
- Reconciliation for `Assets:Bank:Everyday` now reports `AGREE`.

## Cleanup

```sh
rm -rf /tmp/gnucash-importer-quickstart-003
```
