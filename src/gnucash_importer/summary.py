"""Check balance chains and turn mapped rows into records and per-account summaries."""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from gnucash_importer.errors import DataError, Problem
from gnucash_importer.mapping import AccountMapping, MappingOutcome
from gnucash_importer.models import BookAccount, ImportedTransaction
from gnucash_importer.parsers.csv_export import ExportRow
from gnucash_importer.parsers.formats import ExportFormat, RowOrder

ELLIPSIS = "…"


@dataclass(frozen=True, slots=True)
class AccountSummary:
    """What was read for one GnuCash account (FR-012)."""

    account: BookAccount
    last4: str | None
    count: int
    earliest: date
    latest: date
    opening_balance: Decimal | None  # oldest row's balance minus its amount
    closing_balance: Decimal | None  # newest row's balance


@dataclass(frozen=True, slots=True)
class SkippedAccount:
    """An export account not mapped in GnuCash; its rows were skipped (FR-023)."""

    last4: str | None
    row_count: int


@dataclass(frozen=True, slots=True)
class RunResult:
    """Everything a clean run produced."""

    format_name: str
    records: tuple[ImportedTransaction, ...]
    summaries: tuple[AccountSummary, ...]
    skipped: tuple[SkippedAccount, ...]
    empty_files: tuple[Path, ...] = ()  # files read that held no rows (header only)


def account_label(last4: str | None) -> str:
    """How an account is named in messages: by its last 4 digits only (FR-013)."""
    return f"account {ELLIPSIS}{last4}"


def summarise(
    rows: Sequence[ExportRow],
    mappings: Mapping[str | None, AccountMapping],
    fmt: ExportFormat,
    *,
    files: Iterable[Path] = (),
    earlier: Iterable[Problem] = (),
) -> RunResult:
    """Build records and summaries from parsed rows and the mapping of each account value.

    Problems are collected in the validation order of data-model.md and raised together as
    one DataError, after any `earlier` problems (from reading the files). `files` are the
    files read; those with no rows are listed in `empty_files`. The balance check is
    skipped when there are earlier problems: rows with problems are missing from the chain, so
    it would only report breaks that are not there.
    """
    problems = list(earlier)
    check_balances = not problems
    by_value: dict[str | None, list[ExportRow]] = defaultdict(list)
    for row in rows:
        by_value[row.account_value].append(row)
    problems.extend(_shared_accounts(by_value, mappings))
    problems.extend(_mapping_problems(by_value, mappings))
    resolved = {
        value: (mappings[value], account_rows)
        for value, account_rows in by_value.items()
        if mappings[value].outcome is MappingOutcome.RESOLVED
    }
    if check_balances:
        for mapping, account_rows in resolved.values():
            if len(_files(account_rows)) == 1:  # a shared account is already a problem
                problems.extend(_balance_breaks(_oldest_first(account_rows, fmt), mapping))
    if problems:
        raise DataError(problems)
    records: list[ImportedTransaction] = []
    summaries: list[AccountSummary] = []
    for mapping, account_rows in resolved.values():
        account = _account(mapping)
        records.extend(_record(row, mapping.last4, account, fmt) for row in account_rows)
        summaries.append(_summary(_oldest_first(account_rows, fmt), mapping.last4, account))
    records.sort(key=lambda record: (str(record.source_file), record.source_line))
    summaries.sort(key=lambda summary: summary.account.full_name)
    files_with_rows = {row.file for row in rows}
    skipped = tuple(
        SkippedAccount(last4=mappings[value].last4, row_count=len(account_rows))
        for value, account_rows in by_value.items()
        if mappings[value].outcome is MappingOutcome.SKIPPED
    )
    return RunResult(
        format_name=fmt.name,
        records=tuple(records),
        summaries=tuple(summaries),
        skipped=skipped,
        empty_files=tuple(file for file in files if file not in files_with_rows),
    )


def _account(mapping: AccountMapping) -> BookAccount:
    if mapping.account is None:  # pragma: no cover - a RESOLVED mapping always has one
        raise ValueError("resolved mapping without an account")
    return mapping.account


def _files(account_rows: Sequence[ExportRow]) -> list[Path]:
    """The files an account's rows came from, in order, each listed once per time given."""
    files: list[Path] = []
    previous: tuple[Path, int] | None = None
    for row in account_rows:
        if previous is None or row.file != previous[0] or row.line <= previous[1]:
            files.append(row.file)
        previous = (row.file, row.line)
    return files


def _shared_accounts(
    by_value: Mapping[str | None, Sequence[ExportRow]],
    mappings: Mapping[str | None, AccountMapping],
) -> list[Problem]:
    problems = []
    for value, account_rows in by_value.items():
        files = _files(account_rows)
        if len(files) > 1:
            problems.append(
                Problem(
                    f"appears in more than one file: {', '.join(str(f) for f in files)}",
                    field=account_label(mappings[value].last4),
                )
            )
    return problems


def _mapping_problems(
    by_value: Mapping[str | None, Sequence[ExportRow]],
    mappings: Mapping[str | None, AccountMapping],
) -> list[Problem]:
    problems = []
    for value, account_rows in by_value.items():
        mapping = mappings[value]
        message = _mapping_message(mapping)
        if message is not None:
            problems.append(
                Problem(message, file=account_rows[0].file, field=account_label(mapping.last4))
            )
    return problems


def _mapping_message(mapping: AccountMapping) -> str | None:
    if mapping.outcome is MappingOutcome.AMBIGUOUS:
        names = ", ".join(sorted(account.full_name for account in mapping.candidates))
        return (
            f"matches more than one account code: {names}; give it a CSV import account map "
            "entry in GnuCash or fix the codes"
        )
    if mapping.outcome is MappingOutcome.PLACEHOLDER and mapping.account is not None:
        return (
            f"maps to {mapping.account.full_name}, a placeholder account that cannot hold "
            "transactions; map it to another account in GnuCash"
        )
    if mapping.outcome is MappingOutcome.STALE_MAP:
        return (
            "GnuCash's CSV import account map points to an account that is no longer in the "
            "book; fix or remove the entry in GnuCash"
        )
    return None


def _oldest_first(rows: Sequence[ExportRow], fmt: ExportFormat) -> list[ExportRow]:
    return list(reversed(rows)) if fmt.row_order is RowOrder.NEWEST_FIRST else list(rows)


def _balance_breaks(oldest_first: Sequence[ExportRow], mapping: AccountMapping) -> list[Problem]:
    problems = []
    for older, newer in zip(oldest_first, oldest_first[1:], strict=False):
        if older.balance is None or newer.balance is None:
            continue
        expected = older.balance + newer.amount
        if expected != newer.balance:
            problems.append(
                Problem(
                    f"balance does not follow: {older.balance} + {newer.amount} = {expected}, "
                    f"file says {newer.balance}",
                    file=newer.file,
                    line=min(older.line, newer.line),
                    end_line=max(older.line, newer.line),
                    field=account_label(mapping.last4),
                )
            )
    return problems


def _record(
    row: ExportRow, last4: str | None, account: BookAccount, fmt: ExportFormat
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4=last4,
        date=row.date,
        amount=row.amount,
        narrative=row.narrative,
        bank_category=row.category,
        bank_id=row.bank_id,
        balance_after=row.balance,
        format_name=fmt.name,
        source_file=row.file,
        source_line=row.line,
    )


def _summary(
    oldest_first: Sequence[ExportRow], last4: str | None, account: BookAccount
) -> AccountSummary:
    oldest, newest = oldest_first[0], oldest_first[-1]
    opening = oldest.balance - oldest.amount if oldest.balance is not None else None
    dates = [row.date for row in oldest_first]
    return AccountSummary(
        account=account,
        last4=last4,
        count=len(oldest_first),
        earliest=min(dates),
        latest=max(dates),
        opening_balance=opening,
        closing_balance=newest.balance,
    )
