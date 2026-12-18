# gnucash-importer

CLI that reads a bank CSV export, categorises each transaction (rules first, AI fallback with
approval), skips duplicates, and writes the result into a GnuCash book.

**Status:** reading and checking exports works (`read`). Categorisation, duplicate detection
and writing to the book are later features.

## Installing

Install the tool on the computer that holds your GnuCash book, so it reads (and later
writes) the book in place. It needs [uv](https://docs.astral.sh/uv/); uv fetches Python 3.12
if the computer does not have it.

```powershell
winget install astral-sh.uv        # Windows; see the uv docs for macOS and Linux
```

Then install a tagged release, either from GitHub (the repository is private, so the
computer needs GitHub access: an SSH key on your account, or `gh auth login`):

```powershell
uv tool install "git+ssh://git@github.com/wolffy-au/gnucash-importer@v0.1.0"
```

or from the wheel attached to the
[GitHub release](https://github.com/wolffy-au/gnucash-importer/releases), with no GitHub
access needed on that computer:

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

## Development

```sh
poetry install --with test,lint,dev
poetry run pre-commit install --hook-type pre-commit --hook-type pre-push --hook-type commit-msg
poetry run pytest
```

`poetry.lock` is never updated automatically. Run `poetry lock` deliberately and commit the result.
