"""Command-line entry point: `gnucash-importer read` reads exports and prints a summary."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from gnucash_importer.book import load_book_accounts
from gnucash_importer.errors import EXIT_OK, EXIT_USAGE, DataError, Problem, UsageError
from gnucash_importer.mapping import resolve_account
from gnucash_importer.parsers.csv_export import ExportRow, read_export, read_header
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry
from gnucash_importer.summary import AccountSummary, RunResult, account_label, summarise

log = logging.getLogger(__name__)

ELLIPSIS = "…"
COLUMN_GAP = "  "
NOT_AVAILABLE = "n/a"
NO_ACCOUNT = "-"
NO_TRANSACTIONS = "No transactions found."
SUMMARY_HEADINGS = ("Account", "Acct", "Rows", "From", "To", "Opening", "Closing")
RIGHT_ALIGNED = frozenset({"Rows", "Opening", "Closing"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="gnucash-importer", description="Import bank CSV exports into a GnuCash book."
    )
    parser.add_argument("--version", action="store_true", help="print version and exit")
    commands = parser.add_subparsers(dest="command")
    read = commands.add_parser(
        "read",
        help="read and check exports, and print a per-account summary (writes nothing)",
        description="Read bank CSV exports, check them and print a per-account summary. "
        "Nothing is written.",
    )
    read.add_argument("exports", nargs="+", type=Path, metavar="EXPORT", help="CSV export")
    read.add_argument("--book", required=True, type=Path, help="GnuCash XML book (read-only)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        from importlib.metadata import version

        print(version("gnucash-importer"))
        return EXIT_OK
    if args.command is None:
        parser.print_usage(sys.stderr)
        return EXIT_USAGE
    try:
        result = read_exports(args.exports, args.book)
    except UsageError as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        return error.exit_code
    except DataError as error:
        print_problems(error, sys.stderr)
        return error.exit_code
    print_result(result, len(args.exports), sys.stdout)
    return EXIT_OK


def read_exports(exports: Sequence[Path], book: Path) -> RunResult:
    """Read every export, map its accounts against the book and summarise.

    Follows the validation order of data-model.md: paths, formats, each file's format, rows,
    then mapping and balances; every problem found at one step is reported together.
    """
    _check_paths([("export", export) for export in exports] + [("book", book)])
    registry = FormatRegistry.load(None)
    recognised: list[tuple[Path, ExportFormat]] = []
    problems: list[Problem] = []
    for export in exports:
        try:
            recognised.append((export, _recognise(registry, export)))
        except DataError as error:
            problems.extend(error.problems)
    if problems:
        raise DataError(problems)
    rows: list[ExportRow] = []
    for export, fmt in recognised:
        parsed = read_export(export, fmt)
        log.debug("read %d rows, %d problems", len(parsed.rows), len(parsed.problems))
        rows.extend(parsed.rows)
        problems.extend(parsed.problems)
    accounts = load_book_accounts(book)
    values = dict.fromkeys(row.account_value for row in rows)
    mappings = {value: resolve_account(value or "", accounts) for value in values}
    return summarise(rows, mappings, recognised[0][1], files=exports, earlier=problems)


def _check_paths(paths: Sequence[tuple[str, Path]]) -> None:
    """Raise UsageError for the first path that does not exist or cannot be opened (FR-015)."""
    for kind, path in paths:
        try:
            with path.open("rb"):
                pass
        except OSError as error:
            raise UsageError(f"cannot open {kind} {path}: {error.strerror}") from error


def _recognise(registry: FormatRegistry, export: Path) -> ExportFormat:
    header = read_header(export)
    if not header:
        raise DataError([Problem("the file is empty; format not recognised", file=export)])
    for fmt in registry.formats:
        if fmt.matches(header):
            return fmt
    raise DataError([Problem("format not recognised", file=export)])


def print_problems(error: DataError, out: TextIO) -> None:
    """Print every problem, one per line, then the count line."""
    for problem in error.problems:
        print(problem.render(), file=out)
    count = len(error.problems)
    noun = "problem" if count == 1 else "problems"
    print(
        f"{count} {noun}; nothing was read. Fix the export or the GnuCash mapping and run again.",
        file=out,
    )


def print_result(result: RunResult, file_count: int, out: TextIO) -> None:
    """Print the format line, the per-account summary table and skipped-account warnings."""
    files = "file" if file_count == 1 else "files"
    print(f"Format: {result.format_name} ({file_count} {files})", file=out)
    for empty in result.empty_files:
        print(f"{empty}: no transactions found", file=out)
    if result.summaries:
        print(file=out)
        rows = [SUMMARY_HEADINGS, *(_summary_cells(summary) for summary in result.summaries)]
        widths = [max(len(row[i]) for row in rows) for i in range(len(SUMMARY_HEADINGS))]
        for row in rows:
            cells = [
                cell.rjust(width) if heading in RIGHT_ALIGNED else cell.ljust(width)
                for cell, width, heading in zip(row, widths, SUMMARY_HEADINGS, strict=True)
            ]
            print(COLUMN_GAP.join(cells).rstrip(), file=out)
    if result.skipped:
        print(file=out)
    for skipped in result.skipped:
        rows_word = "row" if skipped.row_count == 1 else "rows"
        print(
            f"Warning: {account_label(skipped.last4)} is not mapped in GnuCash; skipped "
            f"{skipped.row_count} {rows_word}. Map it in GnuCash's CSV import account map or "
            "set its account code to import it.",
            file=out,
        )
    if not result.summaries:
        print(file=out)
        print(NO_TRANSACTIONS, file=out)


def _summary_cells(summary: AccountSummary) -> tuple[str, ...]:
    return (
        summary.account.full_name,
        f"{ELLIPSIS}{summary.last4}" if summary.last4 else NO_ACCOUNT,
        str(summary.count),
        summary.earliest.isoformat(),
        summary.latest.isoformat(),
        _money(summary.opening_balance),
        _money(summary.closing_balance),
    )


def _money(value: object) -> str:
    return NOT_AVAILABLE if value is None else format(value, "f")
