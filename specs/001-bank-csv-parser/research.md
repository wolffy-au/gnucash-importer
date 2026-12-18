# Research: Bank CSV Export Parser

Phase 0 output for [plan.md](plan.md). Each decision resolves an unknown from the plan's
Technical Context.

## R1. Reading accounts from the GnuCash book

- **Decision**: `book.py` reads only the account section of the book with a streaming XML
  parser (`defusedxml.ElementTree.iterparse`), opening plain or gzip-compressed XML by its
  magic bytes, and stops at the first `<gnc:transaction>`. It extracts, per account: GUID,
  name, full name (parent chain), type, code, placeholder flag, and every
  `import-map/csv-account-map` entry. It never opens the book for writing.
- **Rationale**: gnewcash 1.4.0 (the newest release) cannot load the user's real book: its XML
  reader ignores namespaces, so the `<lot:id>` inside the 38 accounts that hold lots
  overwrites the account's own id, and loading fails with `StopIteration` when a split looks
  up its account. The book itself is consistent (every split's account exists). A streaming
  read of the account section took **0.37 s** for 356 accounts and 74 CSV-account-map entries
  on the user's 4.6 MB (65 MB uncompressed) book, and left it byte-for-byte unchanged.
  `defusedxml` refuses entity expansion and external entities, which ruff's `S` rules (S314)
  require for parsing XML that is not fully trusted.
- **Alternatives considered**:
  - *gnewcash*: fails on the user's book (above); would also load all 33,832 transactions
    just to read accounts.
  - *Patch gnewcash / wait for upstream*: the right long-term fix for the write path, but it
    should not block a read-only parser. Raised as a risk for the write-path feature.
  - *stdlib `xml.etree` without defusedxml*: same speed, but unsafe defaults and fails lint.
  - *GnuCash's own Python bindings*: need a GnuCash install with bindings; not portable.
- **Consequence**: `specs/TECHNICAL.md` says `book.py` is the only module that touches
  gnewcash. That stays true (nothing touches gnewcash in this feature), but the write-path
  feature must re-evaluate gnewcash before relying on it. Recorded in the plan's Complexity
  Tracking.

## R2. The CSV account map in the book

- **Decision**: An account's `import-map` frame holds a `csv-account-map` frame whose entries
  are slots `key = <value as it appears in the CSV account column>` and value = the GUID of the
  mapped account. Lookup is exact string equality on the key (GnuCash's own importer behaviour).
- **Rationale**: Verified on the user's book: 74 entries; for all 8 sample accounts the key is
  the 12-digit export account number and it maps to the same account as the account code.
  Other keys show the map is not digit-only (for example `ETH_AUD`, `Transfer From : …`), so
  no digit normalisation is applied to map keys.
- **Alternatives considered**: digit-normalised key matching (would diverge from GnuCash and
  could create false matches on non-numeric keys).

## R3. Formats file

- **Decision**: TOML, read with the standard library's `tomllib`. The importer ships
  `src/gnucash_importer/formats.toml` (package data, loaded with `importlib.resources`) holding
  `debit-credit-balance`. `--formats PATH` replaces it with the user's own file. Schema in
  [contracts/formats-file.md](contracts/formats-file.md).
- **Rationale**: TOML is readable, comment-friendly, needs no dependency on Python 3.12, and
  the project already uses it (`pyproject.toml`). Read-only use matches `tomllib`.
- **Alternatives considered**: YAML (extra dependency, implicit typing pitfalls such as `no`
  becoming `False`); JSON (no comments); Python modules (code, contradicts the clarified
  answer).

## R4. Date formats

- **Decision**: A format's `date_format` is a `strptime` pattern restricted to date
  directives (`%d %m %Y %y %b %B` and literal separators); validated when the formats file is
  loaded. Parsed values are `datetime.date`.
- **Rationale**: Familiar, precise, standard library. Restricting directives rejects time and
  time-zone parts (FR-003) at load time instead of per row.
- **Alternatives considered**: a fixed list of named date styles (less flexible for new
  banks); `dateutil` guessing (ambiguous for dd/mm vs mm/dd, a real risk for this user).

## R5. Amounts

- **Decision**: Parse with `decimal.Decimal` from the stripped string after removing `,`
  thousands separators; accept a leading `-` (except in debit and credit columns, which hold
  unsigned amounts); reject anything else (currency symbols, parentheses, spaces inside the
  number) as a row error. Empty means "not set".
- **Rationale**: Constitution VII (Decimal, never float). The observed format uses `.` decimals
  and no symbols.
- **Alternatives considered**: locale-aware parsing (European `1.234,56`). Deferred: a format
  setting `decimal_separator` can be added when a bank needs it; out of scope now.

## R6. CSV reading

- **Decision**: Standard library `csv` module, file opened with `encoding="utf-8-sig"` (strips
  a BOM) and `newline=""`; strict decoding (a non-UTF-8 file is a data error naming the file).
  Header cells are matched after stripping surrounding whitespace. Line numbers come from
  `csv.reader.line_num`, so quoted multi-line fields still report the right line.
- **Rationale**: Handles the observed quoting (narratives in quotes, embedded commas) with no
  dependency.
- **Alternatives considered**: pandas (heavy, float-by-default), polars (unneeded).

## R7. Command-line interface

- **Decision**: A `read` subcommand: `gnucash-importer read EXPORT... --book BOOK
  [--formats FILE] [--format NAME] [--account "Full:Account:Name"]`, using the existing
  `argparse` entry point. Output is plain text on stdout; errors on stderr; exit codes `0`
  success, `2` usage error, `3` data error (from `specs/TECHNICAL.md`). Contract in
  [contracts/cli.md](contracts/cli.md).
- **Rationale**: Later features add the import itself as further subcommands; `read` is the
  safe, read-only preview the spec describes. `argparse` is already in use.
- **Alternatives considered**: `click`/`typer` (dependency not needed for one subcommand);
  making `read` the default with no subcommand (blocks adding `import` cleanly later).

## R8. Performance

- **Decision**: No special measures. CSV parsing of a few thousand rows is milliseconds; the
  book account read is 0.37 s.
- **Rationale**: Constitution IV. SC-005 (under 5 s excluding opening the book) is met with
  a wide margin; even including the book it is under 1 s on the user's data.
