# Contract: `gnucash-importer read`

Read one or more bank CSV exports, check them, and print a per-account summary. Reads only;
never writes the book, the exports or the formats file (FR-014).

## Synopsis

```text
gnucash-importer read EXPORT [EXPORT ...] --book BOOK
                      [--formats FILE] [--format NAME] [--account FULL:ACCOUNT:NAME]
```

| Option | Required | Meaning |
|---|---|---|
| `EXPORT ...` | yes | One or more CSV files, all in the same format (FR-002) |
| `--book BOOK` | yes | GnuCash XML book, plain or gzip-compressed; opened read-only |
| `--formats FILE` | no | Formats file to use instead of the shipped default (FR-022) |
| `--format NAME` | no | Use this format instead of recognising it from the header (FR-018) |
| `--account NAME` | no | GnuCash account full name for a format with no account column (FR-021); an error with a format that has one |

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Read and summarised (skipped accounts alone do not fail the run) |
| `2` | Usage error: bad or missing options; a path (export, `--book`, `--formats`) that does not exist or cannot be opened (FR-015) |
| `3` | Data error: content of a file that opened: formats file, export, book, format recognition, mapping, balance chain |

## Standard output (exit 0)

Synthetic example:

```text
Format: debit-credit-balance (2 files)

Account                          Acct   Rows  From        To          Opening    Closing
Assets:Bank:Everyday             …3333    41  2026-11-05  2026-12-17    614.05     457.27
Liabilities:Home Loan            …4444     9  2026-11-05  2026-12-17  -1000.00   -1030.00

Warning: account …8888 is not mapped in GnuCash; skipped 12 rows. Map it in GnuCash's CSV
import account map or set its account code to import it.
```

- Accounts are shown by GnuCash full name and last 4 digits only, never the full number
  (FR-013). Without an account column the `Acct` column shows `-`.
- `Opening`/`Closing` show `n/a` for a format with no balance column (FR-012).
- No transactions at all (only header-only files, or every account skipped): `No transactions
  found.` after any warnings (exit 0). A header-only file among others prints
  `FILE: no transactions found` and the other files are still read.

## Standard error (exit 2 or 3)

A data error (exit 3) prints one line per problem, all problems at once (FR-009), then a
count:

```text
export-nov.csv:14: Date: "31/02/2026" is not a valid date for format debit-credit-balance (%d/%m/%Y)
export-nov.csv:22: Debit Amount/Credit Amount: both are set; exactly one must be
export-nov.csv: account …7777: matches more than one account code: Assets:Bank:Bills, Assets:Bank:Old Savings; give it a CSV import account map entry in GnuCash or fix the codes
export-nov.csv:40-41: account …3333: balance does not follow: 950.00 + -20.00 = 930.00, file says 940.00
4 problems; nothing was read. Fix the export or the GnuCash mapping and run again.
```

A usage error (exit 2) prints one line and reads nothing:

```text
gnucash-importer: error: cannot open export export-dec.csv: No such file or directory
```

Format line: `FILE[:LINE[-LINE]]: [FIELD or account …NNNN:] message`. No narrative text, amounts
or account names are written to logs above `DEBUG` (TECHNICAL.md Logging); stdout/stderr above
are user output, not logs.
