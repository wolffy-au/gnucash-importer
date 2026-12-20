# Quickstart: Transfer Pairing and Categorisation Rules

## Prerequisites

- Python 3.12 and Poetry dependencies installed (`poetry install --all-groups`).
- No real financial data in the worktree: every book and export below is generated or
  written by hand, synthetic, and git-ignored once created.
- Read `specs/002-mvp-import-reconcile/quickstart.md` first for the base `import` workflow
  this feature extends; only transfer pairing and `--rules` are covered here.
- This quickstart exercises the fixture book's two already-mapped bank accounts,
  `Assets:Bank:Everyday` (code resolving `000111222333`) and `Assets:Bank:Bills` (code
  resolving `000333444555`, `tests/fixtures/parser_book.py`). The rules scenario assumes the
  implementation has extended that fixture with one more account to route rule matches to
  (e.g. `Assets:Bank:Spare`); substitute whatever target account the finished fixture provides.

## Set up a scratch book

```sh
mkdir -p /tmp/gnucash-importer-quickstart-004
PYTHONPATH=tests poetry run python -c "
from pathlib import Path
from fixtures.parser_book import write_book
write_book(Path('/tmp/gnucash-importer-quickstart-004/book.gnucash'), gzip=False)
"
```

## Scenario 1: an unambiguous transfer pairs into one transaction

```sh
cat > /tmp/gnucash-importer-quickstart-004/transfer.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,10/11/2026,Transfer to Bills,50.00,,950.00,,
000333444555,11/11/2026,Transfer from Everyday,,50.00,550.00,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-004/transfer.csv \
  --book /tmp/gnucash-importer-quickstart-004/book.gnucash
```

Expected (FR-001, FR-002, FR-006, SC-001): the preview's "Transfer pairs" section names both
rows, `Assets:Bank:Everyday` and `Assets:Bank:Bills`, 1 day apart; no `Imbalance` entry is
proposed for either row. Applying with `--apply` writes exactly one transaction with one split
in each real account.

## Scenario 2: an ambiguous candidate is reported, not guessed

Add a third row with the same amount and an equally valid date, so account A has two rows
that could pair with account B's one row. This format lists each account's rows newest-first,
so rewrite the whole file with the new row ahead of the existing `Everyday` row:

```sh
cat > /tmp/gnucash-importer-quickstart-004/transfer.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,12/11/2026,Transfer to Bills again,50.00,,900.00,,
000111222333,10/11/2026,Transfer to Bills,50.00,,950.00,,
000333444555,11/11/2026,Transfer from Everyday,,50.00,550.00,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-004/transfer.csv \
  --book /tmp/gnucash-importer-quickstart-004/book.gnucash
```

Expected (FR-003, SC-002): "Ambiguous transfer candidates" names all rows involved; none of
them appear under "Transfer pairs"; each is still proposed individually (via `--rules`, if
given, else `Imbalance`).

## Scenario 3: a categorisation rule routes a row away from Imbalance

```sh
cat > /tmp/gnucash-importer-quickstart-004/rules.toml <<'EOF'
[[rule]]
pattern = "GREENFIELD GROCER"
account = "Assets:Bank:Spare"
EOF

cat > /tmp/gnucash-importer-quickstart-004/grocery.csv <<'EOF'
Bank Account,Date,Narrative,Debit Amount,Credit Amount,Balance,Categories,Serial
000111222333,12/11/2026,GREENFIELD GROCER 0441,24.50,,975.50,,
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-004/grocery.csv \
  --book /tmp/gnucash-importer-quickstart-004/book.gnucash \
  --rules /tmp/gnucash-importer-quickstart-004/rules.toml
```

Expected (FR-010, FR-013, SC-004): the preview names the matching rule and shows the row
routed to `Assets:Bank:Spare` instead of `Imbalance`.

## Scenario 4: a rule naming a missing account blocks the whole run

```sh
cat > /tmp/gnucash-importer-quickstart-004/rules-bad.toml <<'EOF'
[[rule]]
pattern = "GREENFIELD GROCER"
account = "Expenses:Does:Not:Exist"
EOF

poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-004/grocery.csv \
  --book /tmp/gnucash-importer-quickstart-004/book.gnucash \
  --rules /tmp/gnucash-importer-quickstart-004/rules-bad.toml
```

Expected (FR-009, SC-006): exit code `3`, the offending rule and account named, nothing
written — even though the grocery row would otherwise have matched this rule.

## Scenario 5: no rules file, no transfer candidate — unchanged from today

```sh
poetry run gnucash-importer import /tmp/gnucash-importer-quickstart-004/grocery.csv \
  --book /tmp/gnucash-importer-quickstart-004/book.gnucash
```

Expected (FR-012, FR-016): the row posts to `Imbalance`, exactly as it would without this
feature; the summary reports it under the uncategorised count (FR-014, SC-005).

## Cleanup

```sh
rm -rf /tmp/gnucash-importer-quickstart-004
```
