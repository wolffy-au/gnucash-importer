"""Check balance chains and turn mapped rows into records and per-account summaries."""

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from gnucash_importer.mapping import AccountMapping, MappingOutcome
from gnucash_importer.models import BookAccount, ImportedTransaction
from gnucash_importer.parsers.csv_export import ExportRow
from gnucash_importer.parsers.formats import ExportFormat, RowOrder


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


def summarise(
    rows: Sequence[ExportRow],
    mappings: Mapping[str | None, AccountMapping],
    fmt: ExportFormat,
) -> RunResult:
    """Build records and summaries from parsed rows and the mapping of each account value."""
    by_value: dict[str | None, list[ExportRow]] = defaultdict(list)
    for row in rows:
        by_value[row.account_value].append(row)
    records: list[ImportedTransaction] = []
    summaries: list[AccountSummary] = []
    for value, account_rows in by_value.items():
        mapping = mappings[value]
        if mapping.outcome is not MappingOutcome.RESOLVED or mapping.account is None:
            continue
        records.extend(_record(row, mapping, mapping.account, fmt) for row in account_rows)
        summaries.append(_summary(_oldest_first(account_rows, fmt), mapping, mapping.account))
    records.sort(key=lambda record: (str(record.source_file), record.source_line))
    summaries.sort(key=lambda summary: summary.account.full_name)
    return RunResult(
        format_name=fmt.name,
        records=tuple(records),
        summaries=tuple(summaries),
        skipped=(),
    )


def _oldest_first(rows: Sequence[ExportRow], fmt: ExportFormat) -> list[ExportRow]:
    return list(reversed(rows)) if fmt.row_order is RowOrder.NEWEST_FIRST else list(rows)


def _record(
    row: ExportRow, mapping: AccountMapping, account: BookAccount, fmt: ExportFormat
) -> ImportedTransaction:
    return ImportedTransaction(
        account=account,
        last4=mapping.last4,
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
    oldest_first: Sequence[ExportRow], mapping: AccountMapping, account: BookAccount
) -> AccountSummary:
    oldest, newest = oldest_first[0], oldest_first[-1]
    opening = oldest.balance - oldest.amount if oldest.balance is not None else None
    dates = [row.date for row in oldest_first]
    return AccountSummary(
        account=account,
        last4=mapping.last4,
        count=len(oldest_first),
        earliest=min(dates),
        latest=max(dates),
        opening_balance=opening,
        closing_balance=newest.balance,
    )
