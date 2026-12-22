# gnucash-importer

CLI that reads a bank CSV export, categorises each transaction (rules first, AI fallback with
approval), skips duplicates, and writes the result into a GnuCash book.

**Status:** reading and checking exports works (`read`); so does duplicate-aware importing and
reconciliation (`import`, `reconcile`). AI categorisation is a later feature.

**Writes are dry-run by default.** `import` and `reconcile` only write to the book with
`--apply`; without it, they preview what they would do. `--apply` backs up the book first and
never modifies an existing transaction or split.

## Installing

Install the tool on the computer that holds your GnuCash book, so it reads (and later
writes) the book in place. It needs [uv](https://docs.astral.sh/uv/); uv fetches Python 3.12
if the computer does not have it.

```powershell
winget install astral-sh.uv        # Windows; see the uv docs for macOS and Linux
```

Then install a tagged release, from GitHub:

```powershell
uv tool install "git+https://github.com/wolffy-au/gnucash-importer@v0.1.0"
```

or from the wheel attached to the
[GitHub release](https://github.com/wolffy-au/gnucash-importer/releases):

```powershell
uv tool install .\gnucash_importer-0.1.0-py3-none-any.whl
```

To upgrade, install the newer tag or wheel the same way with `--force`. Run it with your own
paths, quoting any that contain spaces:

```powershell
gnucash-importer read "$HOME\Downloads\export.csv" --book "$HOME\Documents\Home.gnucash"
```

`read` only reads, so it is safe while GnuCash has the book open. Later features that write to
the book will need GnuCash closed first.

## Reading exports

```sh
gnucash-importer read EXPORT [EXPORT ...] --book BOOK \
    [--formats FILE] [--format NAME] [--account FULL:ACCOUNT:NAME]
```

`read` reads one or more CSV exports in one format, maps each bank account to a GnuCash
account, checks the running balance and prints a per-account summary. It never changes the
book, the exports or the formats file.

```text
Format: debit-credit-balance (1 file)

Account                Acct   Rows  From        To             Opening     Closing
Assets:Bank:Bills      …4555     2  2026-11-06  2026-11-15       50.00       69.75
Assets:Bank:Everyday   …2333     5  2026-11-05  2026-12-17     1000.00     1871.50
```

- **Accounts** are found by GnuCash's CSV import account map first, then by the GnuCash
  account code (digits only; a code may omit the number's leading digits if only one code
  matches). An account in neither is skipped with a warning. Accounts are only ever shown
  by their last 4 digits.
- **Problems** (a bad date or amount, a balance that does not add up, an ambiguous or
  placeholder account) are all reported at once as `file:line: field: message`, and nothing
  is read.
- **Formats** are defined in a TOML formats file, not in code. The importer ships one,
  `debit-credit-balance`; `--formats` replaces it with your own, `--format` names the format
  instead of recognising it from the header, and `--account` names the GnuCash account for a
  format with no account column.

Full details: the [`read` command contract](specs/001-bank-csv-parser/contracts/cli.md) and
the [formats file contract](specs/001-bank-csv-parser/contracts/formats-file.md).

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Read and summarised (skipped accounts alone do not fail the run) |
| `2` | Usage error: bad options, or a path that does not exist or cannot be opened |
| `3` | Data error: the content of the formats file, an export or the book is wrong |

## Importing

```sh
gnucash-importer import EXPORT [EXPORT ...] --book BOOK \
    [--formats FILE] [--format NAME] [--account FULL:ACCOUNT:NAME] \
    [--apply] [--accept-possible-duplicate SOURCE_FILE:LINE ...] \
    [--allow-imbalance-adjustment] [--rules FILE] [--no-bayes-categorisation] \
    [--skip-unreconciled-accounts]
```

`import` takes the same export, format and account options as `read`, then checks each row
against the book for duplicates and reconciles opening/closing balances, before any write.

```sh
gnucash-importer import tests/fixtures/reconcile-all-accounts.csv \
    --book tests/fixtures/reconcile-book.gnucash --apply
```

- Without `--apply`, it prints duplicate classifications (new, duplicate, possible duplicate)
  and the reconciliation preview, and writes nothing. Each possible duplicate is printed with
  its source file and line.
- `--accept-possible-duplicate SOURCE_FILE:LINE` accepts exactly one possible duplicate,
  named by the file and line it was reported at; repeat the flag to accept several. A possible
  duplicate not named this way is never written. An unrecognised target is a usage error.
- `--apply` re-checks duplicates and reconciliation, then backs up the book and writes only the
  new rows plus any accepted possible duplicates, atomically. Existing transactions are never
  modified. A reconciliation mismatch the import would introduce blocks `--apply`; a mismatch
  that already existed in the book does not. A GnuCash lock blocks apply with no change to the
  book.
- `--allow-imbalance-adjustment` corrects an identified wrong-amount entry instead of
  blocking `--apply`: when an incoming row matches an existing, `online_id`-free split's
  date and description but not its amount, the matched split's amount is rewritten to the
  incoming row's amount and one new, review-flagged split is added to the same transaction
  in Imbalance, e.g. `Import adjustment - needs review: corrected from 100.00 to 99.50`. The
  incoming row is never written as its own separate transaction once it has corrected an
  existing one. Without the flag, such a row is reported but not written, and a resulting
  reconciliation mismatch still blocks `--apply` exactly as today. With no
  `AMOUNT_MISMATCH` candidates, the flag has no effect. Every candidate is named with its
  account, old and new amount, and its source file:line, date and narrative, both in the
  dry-run preview and in the success line of an apply that corrected one or more splits.
- Account numbers and `online_id` values are only ever shown by their last 4 digits.
- A row whose bank id matches an `online_id` on a split in a *different* account than it was
  mapped to is printed under "Probable account mis-mappings" — a warning to check the mapping,
  not a block; the row still imports as new.
- Before categorisation, every pair of new rows with exactly opposite amounts in two
  different accounts within 3 days is treated as one transfer between the user's own
  accounts and written as a single transaction with a real split in each account — never
  through Imbalance. A row with more than one equally valid candidate is never guessed: it
  and every candidate are reported under "Ambiguous transfer candidates" and categorised
  normally instead.
- `--rules FILE` names a TOML file of `[[rule]]` tables (`pattern`, `account`), checked in
  file order as a case-insensitive substring of each unpaired row's narrative; the first
  match routes that row to its account instead of Imbalance. A path that can't be opened is
  a usage error; malformed TOML or a rule naming a missing or placeholder account blocks the
  whole run (data error), even if another rule in the same file would have matched. Every
  unpaired row's outcome, matched or not, is named in the preview; the summary reports how
  many remain uncategorised.
- Any row still unmatched by a rule is, by default, checked against the book's own learned
  Bayesian history (`import-map-bayes`, the same data `suggest-rules` reads) before falling
  through to Imbalance: every surviving token (after the same noise/recency cleanup
  `suggest-rules` applies) found in the row's narrative contributes its account's historical
  count, summed across tokens, and the row is only ever routed this way when one account's
  combined score clearly leads every other candidate by a defined margin — never a guess on
  weak or single-token evidence. A match from this method is named under "Bayes matches"
  in the preview, separately from rule matches and from the uncategorised count, with its
  winning and runner-up scores shown. `--no-bayes-categorisation` disables this step; an
  unmatched row then routes straight to Imbalance exactly as before this method existed.
- `--skip-unreconciled-accounts` changes what a reconciliation mismatch blocks: instead of
  the whole `--apply` run being blocked when any one mapped account would introduce a new
  mismatch (FR-011), that account's rows are named under "Skipping accounts with an
  unresolved reconciliation mismatch" and excluded from the write; every other account's
  rows are written as usual. Without the flag, one mismatching account still blocks the
  entire run.

Full details: the [`import` command contract](specs/002-mvp-import-reconcile/contracts/cli.md),
its [opt-in split correction extension](specs/003-imbalance-adjustment/contracts/cli.md),
[transfer pairing and categorisation rules](specs/004-transfers-and-rules/contracts/cli.md),
and [the Bayesian second-tier categorisation step](specs/006-bayes-token-classifier/contracts/cli.md).

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Preview succeeded, or apply completed with reconciliation agreement |
| `2` | Usage error, including an unrecognised `--accept-possible-duplicate` target, or a lock error |
| `3` | Data error: the content of the formats file, an export or the book is wrong |
| `4` | Reconciliation mismatch, before or after the write; a post-write mismatch leaves the written transactions in the book, and the run is still reported as failed |

## Reconciling

```sh
gnucash-importer reconcile EXPORT [EXPORT ...] --book BOOK \
    [--formats FILE] [--format NAME] [--account FULL:ACCOUNT:NAME] \
    [--apply] [--accept-possible-duplicate SOURCE_FILE:LINE ...]
```

`reconcile` takes the same options as `import`, so it identifies the same tool-imported splits
the matching `import` run would have written, and marks them reconciled in the book.

```sh
gnucash-importer reconcile tests/fixtures/reconcile-all-accounts.csv \
    --book tests/fixtures/reconcile-book.gnucash --apply
```

- Without `--apply`, it previews which matched splits would be marked reconciled and writes
  nothing.
- `--apply` sets the reconciled state and statement date only on matched splits this tool
  imported; it never touches an existing hand-entered split, and never touches a split
  belonging to an unaccepted possible duplicate. `--accept-possible-duplicate` works the same
  way as on `import`.
- Apply proceeds, per account, only when that account's reconciled balance would agree exactly
  with the bank's closing balance once the matched splits are marked; otherwise no split is
  marked and the mismatch is reported. A GnuCash lock blocks apply with no change to the book.

Full details: the [`reconcile` command contract](specs/002-mvp-import-reconcile/contracts/cli.md).

### Exit codes

Same as `import`: `0` on a successful preview or apply, `2` on a usage or lock error, `3` on
invalid export, format or book content, `4` when the account's reconciled balance disagrees
with the bank's closing balance.

## Suggesting rules

```sh
gnucash-importer suggest-rules --book BOOK --out FILE [--rules EXISTING.toml] [--force]
```

`suggest-rules` reads the book's own GnuCash Bayesian import data — the word-to-account
associations GnuCash's CSV/OFX/QIF importers already learn every time a transaction is
manually categorised in GnuCash itself — and writes every clean, unambiguous word as a
`[[rule]]` to `--out`, in the same format `import --rules` reads. No AI, no network call: it
only reads data the book already has.

```sh
gnucash-importer suggest-rules --book ~/Documents/Home.gnucash --out rules-suggested.toml
```

- The book is never written to; `--out` is the only file this command writes.
- Dropped as noise: amount-like and purely numeric words, words under 3 characters, a word
  seen fewer than twice, a word pointing at an account no longer in the book, a placeholder
  account, or an Imbalance account, and a word with more than one surviving candidate
  account (never guessed).
- `--rules EXISTING.toml` skips any word an existing rules file would already match, so
  suggesting again after adopting earlier suggestions never offers a duplicate.
- `--out` refuses to overwrite a file that already exists unless `--force` is given.
- Like any rules file, the output is the user's own data (merchant and category names) —
  never commit it.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Suggestions written to `--out` (even if none were found) |
| `2` | Usage error: a bad `--book` or `--rules` path, or `--out` exists without `--force` |
| `3` | Data error: the book, or an existing `--rules` file, is invalid |

## Checking Bayesian accuracy

```sh
gnucash-importer bayes-accuracy --book BOOK
```

`bayes-accuracy` retrospectively measures `import`'s Bayesian second-tier categorisation step
against the book's own already-categorised transaction history, so its real accuracy can be
checked before trusting the default-on behaviour (or after, to keep an eye on it). For every
transaction already in the book, it removes that transaction's own contribution from the
cleaned Bayesian history (leave-one-out) and asks the classifier what it would have proposed,
then reports how it would have done:

```sh
gnucash-importer bayes-accuracy --book ~/Documents/Home.gnucash
```

```text
Evaluated:    842 transaction(s)
Attempted:    310 (310/842) — this method would have proposed something
  Correct:    298 (298/310 of attempted)
  Wrong:      12 (12/310 of attempted)
  Wrong by account (most often wrong first):
    Expenses:Groceries: 7
    Expenses:Dining: 5
Declined:     40  (a real account existed; this method stayed silent — safe, not wrong)
Not comparable: 492  (originally posted to Imbalance, nothing proposed)
```

- The book is read-only; this command never writes anything.
- `Attempted` is how many transactions the method would have categorised at all (`Correct` +
  `Wrong`); `Declined` is a transaction with a real, known account where the method correctly
  stayed silent rather than guess — never counted the same as `Wrong`. `Not comparable` is a
  transaction originally posted to Imbalance, where there is no real answer to check against.
- Fewer than 100 evaluated transactions prints a note that the rate is too small to be
  meaningful, rather than a misleadingly precise percentage.

### Exit codes

| Code | Meaning |
|---|---|
| `0` | Report printed |
| `2` | Usage error: a bad `--book` path |
| `3` | Data error: the book is invalid |

## Development

```sh
poetry install --with test,lint,dev
poetry run pre-commit install --hook-type pre-commit --hook-type pre-push --hook-type commit-msg
poetry run pytest
```

`poetry.lock` is never updated automatically. Run `poetry lock` deliberately and commit the result.
