# Quickstart: Combined-Evidence Bayesian Categorisation

## Prerequisites

- Python 3.12 and Poetry dependencies installed (`poetry install --all-groups`).
- No real financial data in the worktree: every book and export below is generated or
  written by hand, synthetic, and git-ignored once created.
- Read `specs/004-transfers-and-rules/quickstart.md` first for the base `import` workflow
  (transfer pairing, `--rules`) this feature extends; only this method and `bayes-accuracy`
  are covered here.
- This quickstart uses `tests/fixtures/parser_book.py`'s existing Bayesian fixture data
  (`_BAYES_MAP`: `COFFEE` → `Assets:Bank:Spare` only, `SHARED` → ambiguous across
  `Assets:Bank:Spare` and `Assets:Bank:Bills`, `GHOST` → a deleted account, plus the existing
  too-short/amount-like/seen-once noise tokens). Demonstrating a *successful* match needs at
  least two distinct tokens agreeing on one account (research.md D-004); substitute whatever
  second clean token the finished fixture adds alongside `COFFEE` (e.g. `GROCER` also pointing
  at `Assets:Bank:Spare`) if it is not already there.

## Set up a scratch book

```sh
mkdir -p /tmp/gnucash-importer-quickstart-006
PYTHONPATH=tests poetry run python -c "
from pathlib import Path
from fixtures.parser_book import write_book
write_book(Path('/tmp/gnucash-importer-quickstart-006/book.gnucash'), gzip=False)
"
```

## Scenario 1: two agreeing tokens categorise a row with no matching rule

```sh
cat > /tmp/gnucash-importer-quickstart-006/coffee.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,12/11/2026,COFFEE AND GROCER SUPPLY,8.50,,941.50,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-006/coffee.csv \
  --book /tmp/gnucash-importer-quickstart-006/book.gnucash
```

Expected (FR-002, FR-004, FR-007, SC-003): the preview's "Bayes matches (book's own learned
history):" section names this row, routed to `Assets:Bank:Spare`, with the margin shown (e.g.
`leads 10 to 0`); no `Imbalance` entry is proposed for it.

## Scenario 2: a single agreeing token is not enough on its own

```sh
cat > /tmp/gnucash-importer-quickstart-006/coffee-only.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,12/11/2026,COFFEE ONLY,4.20,,937.30,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-006/coffee-only.csv \
  --book /tmp/gnucash-importer-quickstart-006/book.gnucash
```

Expected (research.md D-004, User Story 2): even though `COFFEE` alone points unambiguously
at `Assets:Bank:Spare`, one surviving token is below `MIN_DISTINCT_TOKENS` (2), so this row is
**not** categorised by this method — it posts to `Imbalance`, exactly as without this feature.
This is the exact case the earlier single-token approach got wrong.

## Scenario 3: an ambiguous token contributes nothing, and the opt-out flag disables the method

```sh
cat > /tmp/gnucash-importer-quickstart-006/shared.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,12/11/2026,SHARED EXPENSE GHOST ENTRY,15.00,,922.30,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-006/shared.csv \
  --book /tmp/gnucash-importer-quickstart-006/book.gnucash \
  --no-bayes-categorisation
```

Expected (FR-005, FR-008, SC-004): `SHARED` is ambiguous across two live accounts and `GHOST`
points only at a deleted account, so even without the flag this row would not have been
categorised by this method. With `--no-bayes-categorisation` passed, the row posts to
`Imbalance` exactly as it would have before this feature existed, row for row.

## Scenario 4: checking how trustworthy this is against real history

```sh
poetry run gnucash-importer bayes-accuracy --book /tmp/gnucash-importer-quickstart-006/book.gnucash
```

Expected (FR-009..FR-011, FR-013, SC-001): a report of how many of the book's own already-
categorised transactions this method would have proposed correctly, using leave-one-out
history (research.md D-008) so a transaction's own outcome never leaks into its own score.
Against this small synthetic fixture the report will state there is too little history for a
meaningful rate (fewer than 100 transactions) — this is itself the expected, correct output
for a fixture this size (FR-011), not an error.

## Cleanup

```sh
rm -rf /tmp/gnucash-importer-quickstart-006
```
