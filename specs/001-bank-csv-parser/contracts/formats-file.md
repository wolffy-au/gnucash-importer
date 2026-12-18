# Contract: Formats File

The user-editable file that defines export formats (FR-017, FR-022). Format: TOML
([research R3](../research.md#r3-formats-file)). The importer ships a default at
`src/gnucash_importer/formats.toml`; `--formats PATH` replaces it entirely.

## Schema

The file holds an array of tables named `format`. Keys not listed here are errors (catches
typos).

```toml
[[format]]
name = "debit-credit-balance"   # required; unique; lowercase letters, digits, hyphens
date_column = "Date"            # required
narrative_column = "Narrative"  # required
date_format = "%d/%m/%Y"        # required; strptime date directives only: %d %m %Y %y %b %B
row_order = "newest-first"      # required; "newest-first" or "oldest-first"
account_column = "Bank Account" # optional; omit when the export has no account column
balance_column = "Balance"      # optional; omit when the export has no running balance
category_column = "Categories"  # optional
bank_id_column = "Serial"       # optional

[format.amount]                 # required
style = "debit-credit"          # "debit-credit" or "signed"
debit_column = "Debit Amount"   # style = "debit-credit": money out
credit_column = "Credit Amount" # style = "debit-credit": money in
# column = "Amount"             # style = "signed"
# money_out = "negative"        # style = "signed": "negative" or "positive"
```

## Rules

- Every column named in a definition is a **required column**: a file's header matches the
  format when it contains all of them (order and extra columns do not matter).
- One column may play only one role in a definition.
- `date_format` must contain a day (`%d`), a month (`%m`, `%b` or `%B`) and a year (`%Y` or
  `%y`); `%%` is a literal percent sign.
- Every problem in the file is reported at once, then the run stops before any export is
  read.
- Header and column names are compared after trimming surrounding whitespace, case-sensitively.
- The shipped default file must not name a bank (FR-016); a user's own file may.

## Errors (exit code 3)

A `--formats` path that does not exist or cannot be opened is a usage error (exit 2), not
one of these. Each content error names the file, the format (when known) and the setting, for example:

```text
formats.toml: format "my-bank": date_format: "%d/%m/%Y %H:%M" uses a time directive (%H); only date directives are allowed
formats.toml: format "my-bank": amount.style: unknown value "single"; expected "debit-credit" or "signed"
formats.toml: duplicate format name "debit-credit-balance"
formats.toml: invalid TOML: Expected '=' after a key in a key/value pair (at line 7, column 6)
formats.toml: format "my-bank": amount.credit_column: "Narrative" is already the narrative_column; one column may play only one role
```

## Shipped default

`src/gnucash_importer/formats.toml` contains exactly the `debit-credit-balance` definition
shown above (FR-019).
