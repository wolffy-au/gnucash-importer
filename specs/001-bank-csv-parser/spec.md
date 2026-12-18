# Feature Specification: Bank CSV Export Parser

**Feature Branch**: `feature/001-bank-csv-parser`

**Created**: 2026-12-19

**Status**: Draft

**Input**: User description: "Bank CSV export parser (first feature; categorisation, dedupe,
transfers and the book write path are separate later features). Read a bank CSV export into
in-flight transaction records, map each account to a GnuCash account (GnuCash's CSV account
map first, then the account code), validate the running balance, and report problems without
printing full account numbers. Formats are defined separately so other banks' CSV exports can
be added without changing the record or later steps."

## Clarifications

### Session 2026-12-19

- Q: Where should format definitions live: built into the importer, or in a file you can edit? → A: A user-editable settings file (option B); new formats need no code change, and the file is validated before use.
- Q: Should one run accept several export files at once? → A: One or more files per run, all in the same format (option C); an account appearing in two files is a data error.
- Q: If an all-accounts export includes a bank account you don't track in GnuCash, what should the importer do? → A: Skip any unmapped account automatically, with a warning in the summary (option C); ambiguous or placeholder mappings remain data errors.

## User Scenarios & Testing *(mandatory)*

![Use case diagram: reading an export, with its included steps and the error path](diagrams/use-cases.svg)

*Use cases: both export kinds specialise "Read export(s)" (one or more files in one format, FR-002), which always recognises the format (loading and validating the formats file), maps accounts and summarises; the balance check applies only to formats with a balance column, naming the account only to formats without an account column, and any data error stops the run. Source: [`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Read an all-accounts export into checked transactions (Priority: P1)

The user downloads one CSV export holding the recent transactions of all their accounts and
points the importer at it together with their GnuCash book. The importer recognises the
export's format, reads every row, works out which GnuCash account each row belongs to, and
shows a per-account summary (GnuCash account name, last 4 digits of the bank account, number
of transactions, date range, opening and closing balance). Nothing is written to the book.

**Why this priority**: Every later step (categorisation, duplicate detection, transfers,
writing, reconciliation) consumes these records. Without a correct read, nothing else can
be trusted.

**Independent Test**: Run the importer on a synthetic all-accounts export in the
debit-credit-balance format and a synthetic book that maps those accounts; the summary lists
each account with the right counts, dates and balances, and the book file is unchanged.

**Acceptance Scenarios**:

1. **Given** an export with rows for three accounts and a book that maps those account numbers,
   **When** the user runs the importer, **Then** every row becomes one record attached to the
   right GnuCash account and the summary shows three accounts.
2. **Given** a row with a value in Debit Amount, **When** it is read, **Then** its record
   amount is negative (money out of the account); **Given** a row with a value in Credit
   Amount, **Then** its record amount is positive.
3. **Given** an account number that appears in GnuCash's CSV account map, **When** the importer
   maps it, **Then** it uses the mapped GnuCash account, whatever the account codes say.
4. **Given** an account number not in the CSV account map and a book whose account code is
   written with separators (for example spaces or dashes), **When** the importer maps it,
   **Then** the code matches on digits alone.
5. **Given** an account number not in the CSV account map and a book account code that omits
   the account number's leading digits, **When** it is the only code that is a digit-suffix of
   the account number, **Then** it matches.
6. **Given** two rows identical in account, date, narrative and amount, **When** they are
   read, **Then** both become separate records.

---

### User Story 2 - Be told clearly when the export or the mapping is wrong (Priority: P1)

When the file is malformed, an account maps ambiguously or to a placeholder, or the running
balance does not add up, the user gets an actionable message that names the file, the line and
the field (or the last 4 digits of the account), and the run stops before anything further
happens.

**Why this priority**: A silent mistake in a ledger is worse than a refused run. This is as
critical as reading correctly.

**Independent Test**: Feed synthetic exports with each kind of defect; each produces the
specified message and a data-error exit, and no records are passed on.

**Acceptance Scenarios**:

1. **Given** an export account number that is in neither the CSV account map nor any account
   code, **When** the importer runs, **Then** its rows are skipped, the run continues, and the
   summary warns that account …NNNN (last 4 digits) was skipped with its row count, telling the
   user to map it in GnuCash (CSV import account map or account code) if they want it imported.
2. **Given** an export account number that matches two or more account codes and is not in the
   CSV account map, **When** the importer runs, **Then** it stops with a data error naming the
   last 4 digits and the candidate GnuCash account names, and never picks one.
3. **Given** a row whose date does not match the format's date format, whose amount is not a
   number, or which breaks the format's amount convention (for example both or neither of Debit
   Amount and Credit Amount), **When** the importer runs, **Then** it reports each such row by
   line number and field and stops.
4. **Given** a format with a Balance column and a row whose amount does not take the previous
   (older) row's balance to its own balance for the same account, **When** the importer runs,
   **Then** it reports the break by account (last 4 digits) and line numbers and stops.
5. **Given** any error or summary message, **When** it is shown, **Then** no full bank account
   number appears in it.
6. **Given** two export files that both contain rows for the same account, **When** the user
   runs the importer on both, **Then** it stops with a data error naming the account (last 4
   digits) and both files.
7. **Given** two export files in different formats, **When** the user runs the importer on both,
   **Then** it stops with a data error naming each file and its format.

---

### User Story 3 - Import a single-account export (Priority: P2)

The user sometimes downloads an export for one account only. It is read the same way, and the
summary shows that one account.

**Why this priority**: Supported input shape, but the all-accounts export covers the common
case.

**Independent Test**: Run on a synthetic export containing one account; the result equals the
corresponding subset of an all-accounts run.

**Acceptance Scenarios**:

1. **Given** an export with rows for one account only, **When** the user runs the importer,
   **Then** the summary lists exactly that account with correct counts and balances.
2. **Given** two single-account exports for different accounts in the same format, **When** the
   user runs the importer on both at once, **Then** the summary lists both accounts, and each
   record names the file it came from.

---

### User Story 4 - Choose and check the export format (Priority: P2)

The importer works out which supported format an export is in from its header, or the user
names the format explicitly. A file in a format the importer does not know is refused with a
list of the formats it does know. Supporting another bank later means adding a format
definition to the formats file, with no code change.

**Why this priority**: Only one format exists today, but recognising formats explicitly is
what keeps other banks' exports from being misread, and keeps the door open to them.

**Independent Test**: Run on synthetic files: one in the debit-credit-balance format (recognised
automatically), the same file with the format named explicitly (same result), a file with an
unknown header (data error listing supported formats), a synthetic second format with no
account or Balance column, defined only in a test formats file (read correctly when the user
names the account; balance check and balances skipped), and an invalid formats file (data error
naming the file, format and setting).

**Acceptance Scenarios**:

1. **Given** a file whose header matches exactly one supported format, **When** the user runs
   the importer without naming a format, **Then** that format is used and named in the output.
2. **Given** the user names a format explicitly, **When** the file's header lacks a column that
   format requires, **Then** the run stops with a data error naming the format and the missing
   columns.
3. **Given** a file whose header matches no supported format, **When** the importer runs,
   **Then** it stops with a data error that lists the supported formats.
4. **Given** a file whose header matches more than one supported format, **When** the user does
   not name a format, **Then** the run stops with a data error listing the matching formats and
   asking the user to name one.
5. **Given** a format with no account column, **When** the user names the GnuCash account,
   **Then** every row is attached to it; **When** the user does not name an account, **Then**
   the run stops with a data error saying an account must be named.
6. **Given** a format with no Balance column, **When** the file is read, **Then** no balance
   check is made and the summary shows the opening and closing balance as not available.
7. **Given** a formats file with an invalid or duplicate definition, **When** the importer
   starts, **Then** it stops with a data error naming the file, the format and the setting,
   before reading any export.

---

### Edge Cases

- **Header only / no rows**: reported as "no transactions found" for that file; not an error,
  and other files in the same run are still read.
- **Empty file (zero bytes, no header)**: its format cannot be recognised, so it is a data
  error naming the file (FR-018).
- **The same file given twice**: its accounts appear in two files, so it is a data error.
- **Blank lines** (including trailing): ignored.
- **Missing required column** of the recognised or named format: data error naming the format
  and the missing columns; nothing is read.
- **Extra or reordered columns**: columns are found by header name; extra columns are ignored.
- **Byte-order mark** at the start of the file: tolerated. **File not valid UTF-8**: data error
  naming the file.
- **Negative balances** (for example a loan account): read correctly with a leading minus.
- **Amounts with thousands separators** (for example `1,234.56`): read correctly.
- **Narrative with commas, quotes or trailing spaces**: kept exactly as in the file;
  normalisation is left to duplicate detection.
- **Empty Serial / Categories**: allowed; the record simply has no bank id or bank category.
- **Empty account cell** (in a format with an account column): a row error naming the line and
  column, not an unmapped account.
- **A cell too large or malformed for CSV reading**: a data error naming the file and line.
- **Same account split across non-adjacent rows**: rows are grouped by account before the
  balance check; within an account the format's row order is kept.
- **Matched GnuCash account is a placeholder** (by CSV account map, code or the user's named
  account): data error naming the account, because transactions cannot be posted to it.
- **Account value with no digits** (possible in other formats): looked up in the CSV account map
  only; if absent there, it is unmapped and skipped (FR-023).
- **Every account in the run is unmapped**: all rows are skipped; the output shows the
  warnings and `No transactions found.`, and the run still succeeds.
- **Stale CSV account map entry** (its GnuCash account was deleted from the book): data error
  naming the last 4 digits; the account codes are not tried instead (FR-007).

## Requirements *(mandatory)*

### Functional Requirements

![Activity diagram of reading an export](diagrams/activity-read-export.svg)

*Activity: every path given must exist and open, or it is a usage error (FR-015); the formats file is validated (FR-022), each export file's format is recognised or named (FR-018) and all files must share it (FR-002); then every row and account is checked and all problems are collected before the run stops (FR-009); a clean run only summarises. Source: [`diagrams/activity-read-export.puml`](diagrams/activity-read-export.puml).*

#### Formats

- **FR-017**: Each supported format MUST be defined by: a name, its recognised header (required
  column names), its date format, its amount and sign convention (separate debit and credit
  columns, or one signed amount column and which sign means money out), its row order (newest
  or oldest first), whether it has an account column, and whether it has a balance column.
  Supporting another bank MUST mean adding a format definition, without changing the
  imported transaction record or any later step.
- **FR-022**: Format definitions MUST live in a user-editable formats file, not in the
  importer's code, so a new format needs no code change or release. The importer ships a default
  formats file holding debit-credit-balance; the user can point it at their own file instead.
  The file MUST be validated before any export is read: a file whose content cannot be parsed, a
  definition with a missing or invalid setting (for example an unknown date format or sign
  convention), or two definitions with the same name is a data error naming the file, the
  format and the setting, and nothing is read. A formats file path that does not exist or
  cannot be opened is a usage error (FR-015).
- **FR-018**: The system MUST recognise a file's format from its header, and MUST let the user
  name the format explicitly instead. A header that matches no supported format is a data error
  listing the supported formats; a header that matches more than one is a data error asking the
  user to name one.
  With several files, every file MUST be in the same format (the named one, or the one
  recognised for each file); files in different formats are a data error naming each file and
  its format.
- **FR-019**: The system MUST support one format in this feature, named **debit-credit-balance**:
  header `Bank Account, Date, Narrative, Debit Amount, Credit Amount, Balance, Categories,
  Serial`; dates dd/mm/yyyy; separate Debit Amount (money out) and Credit Amount (money in)
  columns; rows newest first; has an account column (Bank Account) and a balance column
  (Balance). Categories and Serial are optional values.
- **FR-020**: Only CSV files are in scope. Non-CSV formats (for example OFX and QIF) are out of
  scope for now, though they would produce the same imported transaction record.

#### Reading rows

- **FR-001**: The system MUST locate columns by header name, as defined by the file's format.
- **FR-002**: The system MUST accept one or more export files per run, all in the same format;
  each file may contain one account or several. Records from all files are combined and the
  summary covers them all. An account that appears in more than one file is a data error naming
  the account (last 4 digits) and the files. A format with no account column takes one file per
  run, because the named account (FR-021) applies to every row.
- **FR-003**: The system MUST read dates in the format's date format as calendar dates with no
  time or time zone.
- **FR-004**: The system MUST read amounts and balances as exact decimal values, never as
  approximations, accepting an optional leading minus and thousands separators.
- **FR-005**: The system MUST produce a signed amount per row by the format's sign convention:
  money out negative, money in positive. For debit-credit-balance, Debit Amount is money out and
  Credit Amount money in; a row with both or neither set, or with a negative value in either,
  is an error.

#### Account mapping

- **FR-006**: For a format with an account column, the system MUST map each account value to
  exactly one GnuCash account, in this order:
  1. **GnuCash's CSV account map** (the account map GnuCash's own CSV importer keeps in the
     book): an entry whose key equals the account value maps to its GnuCash account.
  2. **Account code** (only if not in the map): comparing digits only, a code matches if its
     digits equal the account value's digits, or, failing any exact match, if it is the only
     code whose digits are a suffix of the account value's digits.

![State machine for resolving one account number](diagrams/state-account-resolution.svg)

*State machine: how one export account value resolves: the user's named account for formats without an account column (FR-021), otherwise GnuCash's CSV account map, then the account code; a stale map entry is a data error and the codes are not tried; an unmapped value is skipped with a warning (FR-006, FR-007, FR-023). Source: [`diagrams/state-account-resolution.puml`](diagrams/state-account-resolution.puml).*

![Object diagram with account mapping examples](diagrams/object-account-mapping.svg)

*Object diagram: worked mapping examples with synthetic numbers: a CSV account map entry (step 1), then account codes (step 2): exact match despite separators, unique suffix, ambiguous suffix (error), no match (skipped). Source: [`diagrams/object-account-mapping.puml`](diagrams/object-account-mapping.puml).*

- **FR-007**: The system MUST stop with a data error when an account value matches more than one
  code, maps to a placeholder account, or matches a CSV account map entry whose GnuCash account
  is no longer in the book (a stale map entry); it MUST never guess or fall back to the codes.
- **FR-023**: An account value that is in neither the CSV account map nor any code (an account
  the user does not track in GnuCash) MUST be skipped, not guessed: its rows produce no records,
  are not balance-checked, and the summary shows a warning per skipped account with its last 4
  digits and row count. Skipping alone does not fail the run.
- **FR-021**: For a format with no account column, the user MUST name the GnuCash account and
  every row is attached to it; if no account is named, the run stops with a data error. A named
  account that does not exist or is a placeholder is a data error.

#### Balances

- **FR-008**: For a format with a balance column, the system MUST check, per account, that each
  row's amount takes the next older row's balance to the row's own balance, and stop with a data
  error listing every break. For a format without one, no balance check is made.

![Timing diagram of an account's balance chain](diagrams/timing-balance-chain.svg)

*Timing diagram: for formats with a balance column, one account's balance row by row, oldest first, and how opening and closing balances are derived (FR-008, FR-012). Source: [`diagrams/timing-balance-chain.puml`](diagrams/timing-balance-chain.puml).*

#### Errors, records and output

- **FR-009**: The system MUST report every malformed row with its line number and field
  rather than skipping it, and stop after reading the whole file so all problems are reported
  at once.
- **FR-010**: The system MUST keep rows that are identical in account, date, narrative and
  amount as separate records.
- **FR-011**: Each record MUST carry: the GnuCash account, the bank account's last 4 digits
  (when the format has an account column), date, signed amount, narrative exactly as in the
  file, bank category (if any), bank id (if any), balance after the transaction (if the format
  has a balance column), the format name, and the source file and line number.
- **FR-012**: The system MUST show the format used and a per-account summary: GnuCash account
  name, last 4 digits (when known), transaction count, earliest and latest date, and, when the
  format has a balance column, opening balance (the oldest row's balance minus its amount) and
  closing balance (the newest row's balance); otherwise both are shown as not available.
  The summary ends with a warning for each skipped account (FR-023).
- **FR-013**: The system MUST NOT show or log a full bank account number anywhere; accounts are
  identified by GnuCash account name and last 4 digits only.
- **FR-014**: The system MUST NOT change the book or any input file; it only reads them.

![Sequence diagram of a successful read-only run](diagrams/sequence-read-only-run.svg)

*Sequence: a successful run reads the formats file, each export file, and the book's accounts and CSV account map, and writes nothing (FR-002, FR-014, FR-018, FR-022, SC-006). Source: [`diagrams/sequence-read-only-run.puml`](diagrams/sequence-read-only-run.puml).*

- **FR-015**: The system MUST exit with the project's data-error code when any data error
  stops the run, and with success when the file was read and summarised. A path given on the
  command line (export, book or formats file) that does not exist or cannot be opened is a
  usage error, not a data error: the file's content was never reached. A file that opens but
  whose content is wrong is a data error.
- **FR-016**: The product's code, documentation, test fixtures and default formats file MUST
  NOT name a specific bank; formats have neutral names such as debit-credit-balance. (A formats
  file the user keeps outside the repository may use any names.)

### Key Entities

![Conceptual class diagram of the parser's entities](diagrams/class-domain.svg)

*Conceptual class diagram: what the parser reads and produces, including the import run and its exports (FR-002), the formats file and its export formats, and GnuCash's CSV account map. Attributes are business terms, not a code design. Source: [`diagrams/class-domain.puml`](diagrams/class-domain.puml).*

- **Export format**: a named definition of one bank's CSV layout (FR-017): recognised header,
  date format, amount and sign convention, row order, and whether it has account and balance
  columns.
- **Formats file**: the user-editable file holding all export format definitions (FR-022); a
  default one ships with the importer.
- **Bank export**: one CSV file in one format; one or more accounts. A run reads one or more
  exports, all in the same format.
- **Imported transaction record**: one row of the export in neutral form (see FR-011),
  independent of the format so other banks can be added without touching later steps.
- **Account mapping**: the link from an export account value to a GnuCash account, taken from
  GnuCash's CSV account map or else the GnuCash account's code; never stored separately by this
  tool.
- **Account summary**: per-account counts, plus warnings for skipped (unmapped) accounts, date range, opening and closing balance (when
  available), used to show the user what was read and, later, for reconciliation.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: For every run, across all its files, the number of records plus the number of
  reported bad rows plus the number of rows skipped for unmapped accounts equals the number of
  non-blank data rows: 100% of rows are accounted for.
- **SC-002**: For every account in a format with a balance column, the summary's closing
  balance equals the export's newest Balance value and its opening balance plus the sum of
  record amounts equals the closing balance, exactly to the cent.
- **SC-003**: Zero full bank account numbers appear in any output, message or log across the
  whole test suite.
- **SC-004**: Every defect class in User Stories 2 and 4 and the Edge Cases produces a message
  naming the file and the line, field, format or last 4 digits, and the user can fix the input
  without reading code.
- **SC-005**: An all-accounts export of a few thousand rows is read and summarised in under
  5 seconds, excluding the time to open the book.
- **SC-006**: Running the importer leaves the book and the export byte-for-byte unchanged.
- **SC-007**: A second format can be supported by adding only its definition to a formats
  file: the test-only synthetic format in User Story 4 is read with no code change at all.

## UML Diagram Coverage

All 14 UML diagram types were considered. Diagrams here clarify *requirements*; structural
diagrams of the code belong in the plan documents: component and package diagrams in
[plan.md](plan.md), the design class diagram in [data-model.md](data-model.md).

| UML diagram | Kind | Used | Why |
|---|---|---|---|
| Use case | Behaviour | [Yes](diagrams/use-cases.puml) | User goals, conditional steps and the error path (US1-US4) |
| Activity | Behaviour | [Yes](diagrams/activity-read-export.puml) | Formats file, format choice, collect-all-errors-then-stop flow (FR-009, FR-018, FR-022) |
| State machine | Behaviour | [Yes](diagrams/state-account-resolution.puml) | Account resolution outcomes (FR-006, FR-007, FR-021, FR-023) |
| Timing | Behaviour | [Yes](diagrams/timing-balance-chain.puml) | Balance chain, opening and closing balance (FR-008, FR-012) |
| Sequence | Behaviour | [Yes](diagrams/sequence-read-only-run.puml) | Read-only interaction with formats file, export and book (FR-014, FR-022) |
| Communication | Behaviour | No | Same interaction as the sequence diagram; adds nothing |
| Interaction overview | Behaviour | No | Only one interaction in this feature |
| Class | Structure | [Yes](diagrams/class-domain.puml) | Conceptual entities, formats and record contents (FR-011, FR-017, FR-022); design classes in [data-model.md](data-model.md) |
| Object | Structure | [Yes](diagrams/object-account-mapping.puml) | Worked mapping examples: CSV account map, then codes (FR-006) |
| Component | Structure | [In plan](diagrams/component-modules.puml) | Module split is a design decision ([plan.md](plan.md)) |
| Package | Structure | [In plan](diagrams/package-layout.puml) | Code layout is a design decision ([plan.md](plan.md)) |
| Composite structure | Structure | No | No internal part structure worth specifying |
| Deployment | Structure | No | Single local CLI on one machine |
| Profile | Structure | No | No custom UML stereotypes |

## Assumptions

- The debit-credit-balance format is as observed in a real all-accounts export (8 accounts,
  ~500 rows, no Serial values); single-account exports in that format use the same columns,
  including Bank Account (confirmed by the user).
- Every account the user imports is mapped in GnuCash, either in GnuCash's CSV account map
  (as the user's book already does for all 8 sample accounts) or by its account code; setting
  this up is the user's job and the error message tells them how.
- A balance-chain break indicates a corrupted or edited export, so it stops the run rather than
  warning (confirmed by the user).
- Reading the book's account list (names, codes, placeholder flag) and GnuCash's CSV account map
  is read-only and in scope; writing to the book, including the CSV account map, is not.
- Other data GnuCash's importer keeps in the book (its learned categorisation data and bank
  transaction ids from earlier imports) is not used by this feature.
- Out of scope: categorisation, duplicate detection against the book, pairing transfers
  between the user's own accounts, reconciliation after import, writing to the book, and
  non-CSV formats. Each is a separate feature that consumes these records.
- The export is treated as untrusted input; tests use synthetic exports and books only.
