"""Command-line entry point: `gnucash-importer read` reads exports and prints a summary."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from gnucash_importer.book import load_book_accounts
from gnucash_importer.errors import EXIT_OK, EXIT_USAGE, DataError, ImporterError, Problem
from gnucash_importer.mapping import AccountMapping, resolve_account
from gnucash_importer.parsers.csv_export import ExportRow, read_export, read_header
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry
from gnucash_importer.summary import AccountSummary, RunResult, summarise

log = logging.getLogger(__name__)

ELLIPSIS = "…"
COLUMN_GAP = "  "
NOT_AVAILABLE = "n/a"
NO_ACCOUNT = "-"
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
    except ImporterError as error:
        print(str(error), file=sys.stderr)
        return error.exit_code
    print_result(result, len(args.exports), sys.stdout)
    return EXIT_OK


def read_exports(exports: Sequence[Path], book: Path) -> RunResult:
    """Read every export, map its accounts against the book and summarise."""
    registry = FormatRegistry.load(None)
    rows: list[ExportRow] = []
    problems: list[Problem] = []
    fmt: ExportFormat | None = None
    for export in exports:
        fmt = _recognise(registry, export)
        parsed = read_export(export, fmt)
        log.debug(
            "read %d rows and %d problems from one export", len(parsed.rows), len(parsed.problems)
        )
        rows.extend(parsed.rows)
        problems.extend(parsed.problems)
    if problems:
        raise DataError(problems)
    assert fmt is not None  # noqa: S101 - argparse requires at least one export
    accounts = load_book_accounts(book)
    mappings: dict[str | None, AccountMapping] = {
        value: resolve_account(value or "", accounts) for value in {r.account_value for r in rows}
    }
    return summarise(rows, mappings, fmt)


def _recognise(registry: FormatRegistry, export: Path) -> ExportFormat:
    header = read_header(export)
    for fmt in registry.formats:
        if fmt.matches(header):
            return fmt
    raise DataError([Problem("format not recognised", file=export)])


def print_result(result: RunResult, file_count: int, out: TextIO) -> None:
    """Print the format line and the per-account summary table."""
    files = "file" if file_count == 1 else "files"
    print(f"Format: {result.format_name} ({file_count} {files})", file=out)
    print(file=out)
    rows = [SUMMARY_HEADINGS, *(_summary_cells(summary) for summary in result.summaries)]
    widths = [max(len(row[i]) for row in rows) for i in range(len(SUMMARY_HEADINGS))]
    for row in rows:
        cells = [
            cell.rjust(width) if heading in RIGHT_ALIGNED else cell.ljust(width)
            for cell, width, heading in zip(row, widths, SUMMARY_HEADINGS, strict=True)
        ]
        print(COLUMN_GAP.join(cells).rstrip(), file=out)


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
