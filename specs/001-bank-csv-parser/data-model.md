# Data Model: Bank CSV Export Parser

Phase 1 output for [plan.md](plan.md). Design-level view of the entities in the
[spec's Key Entities](spec.md#key-entities). All records are immutable
(`@dataclass(frozen=True, slots=True)`); money is `Decimal`, dates are `datetime.date`.

![Design class diagram](diagrams/class-design.svg)

*Design classes, grouped by module: the types below, their fields and relationships. Source: [`diagrams/class-design.puml`](diagrams/class-design.puml).*

## ExportFormat (`parsers/formats.py`)

One definition from the formats file ([contract](contracts/formats-file.md)).

| Field | Type | Rules |
|---|---|---|
| `name` | `str` | Required; unique in the file; `[a-z0-9-]+` |
| `date_column` | `str` | Required column name |
| `narrative_column` | `str` | Required column name |
| `date_format` | `str` | Required; `strptime` pattern with date directives only (R4) |
| `amount` | `DebitCreditAmount \| SignedAmount` | Required; see below |
| `row_order` | `RowOrder` (`NEWEST_FIRST` / `OLDEST_FIRST`) | Required |
| `account_column` | `str \| None` | Absent = format has no account column (FR-021) |
| `balance_column` | `str \| None` | Absent = no balance check, balances "not available" (FR-008) |
| `category_column` | `str \| None` | Optional values |
| `bank_id_column` | `str \| None` | Optional values |

- `DebitCreditAmount(debit_column, credit_column)`: exactly one set per row; debit is money
  out (negative).
- `SignedAmount(column, money_out)`: `money_out` is a `MoneyOut` (`"negative"` or
  `"positive"`); the stored amount is always money-out-negative.
- **Derived** `required_columns`: every column named above (the header must contain all of
  them; extra columns are ignored). A header *matches* a format when it contains all its
  required columns (FR-018); `missing_columns(header)` lists the ones it lacks.
- **Validation** (FR-022): load fails with `FormatsFileError` naming file, format and setting
  for: invalid TOML, missing setting, unknown key, bad date pattern, unknown
  `amount.style` or `money_out`, duplicate `name`, or the same column used for two roles.

## BookAccount (`models.py`)

Read-only snapshot of one GnuCash account (from `book.py`).

| Field | Type | Notes |
|---|---|---|
| `guid` | `str` | |
| `full_name` | `str` | Colon-joined path without the root, e.g. `Assets:Bank:Everyday` |
| `account_type` | `str` | GnuCash type (`BANK`, `CREDIT`, …) |
| `code` | `str \| None` | As stored, separators included |
| `placeholder` | `bool` | |
| `online_id` | `str \| None` | The account's own `online_id` slot (issue #7); never shown or logged beyond its last 4 characters, same as an account number |

## BookAccounts (`book.py`)

| Field | Type | Notes |
|---|---|---|
| `by_guid` | `Mapping[str, BookAccount]` | |
| `csv_account_map` | `Mapping[str, str]` | CSV key → account GUID (R2) |

Methods: `by_full_name(name)`, `codes()` (the accounts that have a code). Built by
`load_book_accounts(path)`. A CSV account map key mapped to two different accounts is a
`BookError`, never a guess.

## ExportRow (`parsers/csv_export.py`, internal)

A parsed, not yet mapped row: `file: Path`, `line: int`, `account_value: str | None`,
`date`, `amount: Decimal`, `narrative: str` (exactly as in the file), `balance: Decimal |
None`, `category: str | None`, `bank_id: str | None`.

## AccountMapping (`mapping.py`)

Result of resolving one account value.

![State machine for resolving one account value](diagrams/state-account-resolution.svg)

*State machine (shared with [spec.md](spec.md#functional-requirements)): its outcome states map to `MappingOutcome` (Ambiguous, Placeholder and StaleMap then become data errors): Resolved → `RESOLVED`, Skipped → `SKIPPED`, Ambiguous → `AMBIGUOUS`, Placeholder → `PLACEHOLDER`, StaleMap → `STALE_MAP`. A missing or invalid named account (FR-021) is not an outcome: it is reported directly as a data error. Source: [`diagrams/state-account-resolution.puml`](diagrams/state-account-resolution.puml).*

| Field | Type | Notes |
|---|---|---|
| `last4` | `str \| None` | Last 4 digits of the account value; `None` for a named account |
| `outcome` | `MappingOutcome` | `RESOLVED`, `SKIPPED` (FR-023), `AMBIGUOUS`, `PLACEHOLDER`, `STALE_MAP` (CSV map entry whose account is not in the book; codes are not tried, FR-007) |
| `account` | `BookAccount \| None` | Set when `RESOLVED` (and `PLACEHOLDER`, for the message) |
| `source` | `MappingSource \| None` | `CSV_MAP`, `CODE`, `NAMED` |
| `candidates` | `tuple[BookAccount, ...]` | For `AMBIGUOUS` |

The full account value is never stored on any output object; only `last4` (FR-013).

## ImportedTransaction (`models.py`)

The neutral record every later feature consumes (FR-011).

| Field | Type |
|---|---|
| `account` | `BookAccount` |
| `last4` | `str \| None` |
| `date` | `date` |
| `amount` | `Decimal` (money out negative) |
| `narrative` | `str` |
| `bank_category` | `str \| None` |
| `bank_id` | `str \| None` |
| `balance_after` | `Decimal \| None` |
| `format_name` | `str` |
| `source_file` | `Path` |
| `source_line` | `int` |

## AccountSummary and RunResult (`summary.py`)

- `AccountSummary`: `account`, `last4`, `count`, `earliest`, `latest`,
  `opening_balance: Decimal | None`, `closing_balance: Decimal | None` (FR-012).
  Opening = oldest row's balance − its amount; closing = newest row's balance; both `None`
  without a balance column.
- `SkippedAccount`: `last4`, `row_count` (FR-023).
- `RunResult`: `format_name`, `records: tuple[ImportedTransaction, ...]`,
  `summaries: tuple[AccountSummary, ...]`, `skipped: tuple[SkippedAccount, ...]`,
  `empty_files: tuple[Path, ...]` (files with a header and no rows: a notice, not a problem).

## Problems and errors (`errors.py`)

- `Problem`: `file: Path | None`, `line: int | None`, `end_line: int | None` (for a line
  range such as a balance break), `field: str | None`, `message: str`. Rendered as
  `file:line[-end_line]: field: message` (CLI contract); unknown parts are left out.
- `ImporterError` (base) → `UsageError` (exit 2: bad options, or a path that does not exist
  or cannot be opened, FR-015), `DataError` (exit 3, content errors; carries
  `problems: tuple[Problem, ...]` so all problems are reported at once, FR-009),
  `FormatsFileError(DataError)`, `BookError(DataError)`.

## Validation order (FR-009)

0. Every path given exists and opens (`UsageError`, exit 2; nothing is read).
1. Formats file (stop on error, nothing else is read).
2. Per file: decode, format recognition/naming, required columns. Problems from every file
   are collected, then the run stops (a file cannot be read without a format).
3. Same format across files (stop on error).
4. Every row of every file: parse; collect row problems. Then: an account value seen in more
   than one file is a problem (FR-002).
5. Mapping per account value; collect ambiguous, placeholder and stale-map problems; record
   skipped accounts.
6. Balance chain per resolved account (when the format has a balance column). Skipped when
   step 4 found row problems (rows missing from the chain would only show false breaks) and
   for an account already reported in more than one file.
7. Any collected problem → `DataError` with all of them; otherwise `RunResult`.
