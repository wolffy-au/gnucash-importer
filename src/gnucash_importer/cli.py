"""Command-line entry point: `read`, `import` and `reconcile` bank CSV exports into a book."""

import argparse
import logging
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from types import MappingProxyType
from typing import TextIO

from gnucash_importer.bayes_accuracy import evaluate as bayes_evaluate
from gnucash_importer.bayes_classifier import classify as bayes_classify
from gnucash_importer.bayes_cleanup import clean as bayes_clean
from gnucash_importer.book import (
    BookAccounts,
    load_bayes_data,
    load_book_accounts,
    load_existing_transactions,
)
from gnucash_importer.duplicate import CROSS_ACCOUNT_BANK_ID_REASON, detect_duplicates
from gnucash_importer.errors import (
    EXIT_OK,
    EXIT_RECONCILIATION,
    EXIT_USAGE,
    DataError,
    Problem,
    UsageError,
)
from gnucash_importer.import_write import (
    ImbalanceGuids,
    apply_batch,
    format_currency,
    mark_imported_reconciled,
)
from gnucash_importer.mapping import (
    ACCOUNT_OPTION,
    AccountMapping,
    resolve_account,
    resolve_named,
)
from gnucash_importer.models import (
    BookAccount,
    CategorisationOutcome,
    DuplicateClassification,
    DuplicateResult,
    ExistingSplit,
    ExistingTransaction,
    ImportedTransaction,
    ReconciliationResult,
    ReconciliationStatus,
    RetrospectiveReport,
    TransferPair,
    TransferPairingResult,
)
from gnucash_importer.parsers.csv_export import ExportRow, read_export, read_header
from gnucash_importer.parsers.formats import ExportFormat, FormatRegistry
from gnucash_importer.reconcile import (
    reconcile_account,
    reconciled_balance,
    tool_imported_matches,
)
from gnucash_importer.rules import RuleSet, RulesFile, validate_rules
from gnucash_importer.suggest_rules import render_toml, suggest_rules
from gnucash_importer.summary import AccountSummary, RunResult, account_label, summarise
from gnucash_importer.transfer import find_transfer_pairs

log = logging.getLogger(__name__)

ELLIPSIS = "…"
COLUMN_GAP = "  "
NOT_AVAILABLE = "n/a"
NO_ACCOUNT = "-"
NO_TRANSACTIONS = "No transactions found."
FULL_ACCOUNT_NAME = "FULL:ACCOUNT:NAME"
EXPORT_HELP = "CSV export"
FORMATS_HELP = "formats file to use instead of the shipped default"
FORMAT_NAME_HELP = "use this format; do not recognise"
ACCOUNT_HELP = "GnuCash account for a format with no account column"
SUMMARY_HEADINGS = ("Account", "Acct", "Rows", "From", "To", "Opening", "Closing")
RIGHT_ALIGNED = frozenset({"Rows", "Opening", "Closing"})


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser: `--version`, and the `read`, `import` and `reconcile` commands."""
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
    read.add_argument("exports", nargs="+", type=Path, metavar="EXPORT", help=EXPORT_HELP)
    read.add_argument("--book", required=True, type=Path, help="GnuCash XML book (read-only)")
    read.add_argument("--formats", type=Path, help=FORMATS_HELP)
    read.add_argument("--format", dest="format_name", metavar="NAME", help=FORMAT_NAME_HELP)
    read.add_argument(
        ACCOUNT_OPTION,
        dest="account",
        metavar=FULL_ACCOUNT_NAME,
        help=ACCOUNT_HELP,
    )
    import_command = commands.add_parser(
        "import",
        help="preview or apply new transactions",
        description="Preview duplicate and balance checks, and optionally write new transactions.",
    )
    import_command.add_argument("exports", nargs="+", type=Path, metavar="EXPORT", help=EXPORT_HELP)
    import_command.add_argument(
        "--book",
        required=True,
        type=Path,
        help="GnuCash XML book to check and, with --apply, write to",
    )
    import_command.add_argument("--formats", type=Path, help=FORMATS_HELP)
    import_command.add_argument(
        "--format", dest="format_name", metavar="NAME", help=FORMAT_NAME_HELP
    )
    import_command.add_argument(
        ACCOUNT_OPTION,
        dest="account",
        metavar=FULL_ACCOUNT_NAME,
        help=ACCOUNT_HELP,
    )
    import_command.add_argument("--apply", action="store_true", help="write the import")
    import_command.add_argument(
        "--accept-possible-duplicate",
        action="append",
        default=[],
        metavar="SOURCE_FILE:LINE",
        help="accept one possible duplicate reported at this source file and line; repeatable",
    )
    import_command.add_argument(
        "--allow-imbalance-adjustment",
        action="store_true",
        help="correct every identified amount-mismatch split instead of blocking --apply",
    )
    import_command.add_argument(
        "--rules", type=Path, help="categorisation rules file (TOML); default: none configured"
    )
    import_command.add_argument(
        "--no-bayes-categorisation",
        action="store_true",
        help=(
            "disable the book's own Bayesian history as a second-tier categorisation step "
            "(default: enabled); a row it would not route to Imbalance exactly as before"
        ),
    )
    import_command.add_argument(
        "--skip-unreconciled-accounts",
        action="store_true",
        help=(
            "apply every account whose rows would reconcile, instead of blocking the whole "
            "run on one account that would not"
        ),
    )
    reconcile = commands.add_parser(
        "reconcile",
        help="preview or apply reconciled-state updates",
        description="Preview, then optionally mark, splits this tool wrote as reconciled.",
    )
    reconcile.add_argument("exports", nargs="+", type=Path, metavar="EXPORT", help=EXPORT_HELP)
    reconcile.add_argument(
        "--book",
        required=True,
        type=Path,
        help="GnuCash XML book to check and, with --apply, write to",
    )
    reconcile.add_argument("--formats", type=Path, help=FORMATS_HELP)
    reconcile.add_argument("--format", dest="format_name", metavar="NAME", help=FORMAT_NAME_HELP)
    reconcile.add_argument(
        ACCOUNT_OPTION,
        dest="account",
        metavar=FULL_ACCOUNT_NAME,
        help=ACCOUNT_HELP,
    )
    reconcile.add_argument("--apply", action="store_true", help="mark matched imported splits")
    reconcile.add_argument(
        "--accept-possible-duplicate",
        action="append",
        default=[],
        metavar="SOURCE_FILE:LINE",
        help="accept one possible duplicate reported at this source file and line; repeatable",
    )
    suggest_rules_command = commands.add_parser(
        "suggest-rules",
        help="suggest a --rules TOML file from the book's own GnuCash Bayesian data",
        description="Clean the book's own GnuCash Bayesian import-map data (issue #5) and "
        "write every unambiguous token as a categorisation rule. Writes only the --out "
        "file; the book is never touched.",
    )
    suggest_rules_command.add_argument(
        "--book", required=True, type=Path, help="GnuCash XML book (read-only)"
    )
    suggest_rules_command.add_argument(
        "--out", required=True, type=Path, help="path to write the suggested rules TOML to"
    )
    suggest_rules_command.add_argument(
        "--rules", type=Path, help="existing rules file; already-covered tokens are skipped"
    )
    suggest_rules_command.add_argument(
        "--force", action="store_true", help="overwrite --out if it already exists"
    )
    bayes_accuracy_command = commands.add_parser(
        "bayes-accuracy",
        help="retrospectively measure the Bayesian classifier's accuracy against the book",
        description="Evaluate every already-categorised transaction in the book with the "
        "combined-evidence Bayesian classifier (leave-one-out) and report how often it "
        "would have matched. Read-only; the book is never touched.",
    )
    bayes_accuracy_command.add_argument(
        "--book", required=True, type=Path, help="GnuCash XML book (read-only)"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the exit code (0, 2 or 3; see contracts/cli.md)."""
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        from importlib.metadata import version

        print(version("gnucash-importer"))
        return EXIT_OK
    if args.command is None:
        parser.print_usage(sys.stderr)
        return EXIT_USAGE
    if args.command == "suggest-rules":
        return _run_suggest_rules(parser, args)
    if args.command == "bayes-accuracy":
        return _run_bayes_accuracy(parser, args)
    try:
        result = read_exports(
            args.exports,
            args.book,
            formats=args.formats,
            format_name=args.format_name,
            account=args.account,
        )
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    if args.command == "import":
        return _run_import(parser, args, result)
    if args.command == "reconcile":
        return _run_reconcile(parser, args, result)
    print_result(result, len(args.exports), sys.stdout)
    return EXIT_OK


def _print_run_error(parser: argparse.ArgumentParser, error: UsageError | DataError) -> int:
    if isinstance(error, DataError):
        print_problems(error, sys.stderr)
    else:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
    return error.exit_code


def _run_import(
    parser: argparse.ArgumentParser, args: argparse.Namespace, result: RunResult
) -> int:
    """Preview duplicates and reconciliation, then apply only when both allow it."""
    try:
        existing = load_existing_transactions(args.book)
        duplicates = detect_duplicates(result.records, existing)
        accepted = _accepted_duplicate_targets(args.accept_possible_duplicate, duplicates)
        accounts = load_book_accounts(args.book)
        new_rows = tuple(
            r.incoming for r in duplicates if r.classification is DuplicateClassification.NEW
        )
        pairing_result = find_transfer_pairs(new_rows)
        unpaired_rows = _unpaired_rows(new_rows, pairing_result)
        rule_set = _load_rule_set(args.rules, accounts)
        outcomes = _categorise(
            unpaired_rows,
            rule_set,
            args.book,
            accounts,
            existing,
            use_bayes=not args.no_bayes_categorisation,
        )
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    to_write = _rows_to_write(duplicates, accepted)
    mismatches = tuple(
        r for r in duplicates if r.classification is DuplicateClassification.AMOUNT_MISMATCH
    )
    corrections = mismatches if (args.apply and args.allow_imbalance_adjustment) else ()
    reconciliation_rows = to_write + _correction_deltas(corrections, existing, result.summaries)
    reconciliations = _reconcile_all(result.summaries, existing, reconciliation_rows)
    print_result(result, len(args.exports), sys.stdout)
    print_duplicate_preview(duplicates, sys.stdout, accounts.by_guid)
    print_transfer_preview(pairing_result, sys.stdout)
    print_categorisation_preview(outcomes, sys.stdout)
    print_reconciliation_preview(reconciliations, sys.stdout)
    blocked = (
        _blocking_account_guids(reconciliations) if args.skip_unreconciled_accounts else frozenset()
    )
    if blocked:
        _print_skipped_accounts(reconciliations, blocked, sys.stdout)
    elif _blocking_mismatch(reconciliations):
        print(
            f"{parser.prog}: error: the proposed import would introduce a new reconciliation "
            "mismatch (FR-011)",
            file=sys.stderr,
        )
        return EXIT_RECONCILIATION
    if not args.apply:
        return EXIT_OK
    accepted_rows_all = tuple(
        r.incoming
        for r in duplicates
        if (r.incoming.source_file, r.incoming.source_line) in accepted
    )
    accepted_rows = tuple(r for r in accepted_rows_all if r.account.guid not in blocked)
    corrections_all = corrections
    corrections_to_apply = tuple(
        c for c in corrections_all if c.incoming.account.guid not in blocked
    )
    transfer_pairs = tuple(
        pair
        for pair in pairing_result.pairs
        if pair.row_a.account.guid not in blocked and pair.row_b.account.guid not in blocked
    )
    outcomes_all = outcomes
    outcomes = tuple(outcome for outcome in outcomes_all if outcome.row.account.guid not in blocked)
    # Every row withheld this run (a blocked account's own rows, per FR-002, or — since a pair
    # is withheld whenever *either* leg is blocked — the clean leg of a pair whose own account
    # never introduced a mismatch) still has to be accounted for below: the post-write check
    # must expect each account to be short by exactly the rows it withheld, not simply skip
    # checking that account outright, or a genuinely new mismatch from something else the same
    # account *did* write this run (an unrelated accepted duplicate or categorised row) would
    # go undetected.
    withheld_rows = (
        tuple(r for r in accepted_rows_all if r.account.guid in blocked)
        + _correction_deltas(
            tuple(c for c in corrections_all if c.incoming.account.guid in blocked),
            existing,
            result.summaries,
        )
        + tuple(
            row
            for pair in pairing_result.pairs
            if pair not in transfer_pairs
            for row in (pair.row_a, pair.row_b)
        )
        + tuple(outcome.row for outcome in outcomes_all if outcome.row.account.guid in blocked)
    )
    withheld_amount: dict[str, Decimal] = {}
    for row in withheld_rows:
        withheld_amount[row.account.guid] = (
            withheld_amount.get(row.account.guid, Decimal("0")) + row.amount
        )
    try:
        batch = apply_batch(
            args.book,
            tuple(args.exports),
            accepted_possible_duplicates=accepted_rows,
            corrections=corrections_to_apply,
            transfer_pairs=transfer_pairs,
            categorisations=outcomes,
        )
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    try:
        post_write = _reconcile_all(result.summaries, load_existing_transactions(args.book), ())
    except DataError as error:
        return _print_run_error(parser, error)
    preview_introduced = {r.account.guid: r.introduced_difference for r in reconciliations}
    for post_result in post_write:
        # AGREE and UNAVAILABLE are never a problem regardless of `introduced_difference`'s
        # sign: a transfer pair's two legs can land on different dates, so a now-written
        # split can fall before one leg's own narrower per-account window and read back as
        # `preexisting_difference` even though the account still agrees overall (D-003's
        # opening/closing split is account-local, not pair-aware).
        if post_result.status is not ReconciliationStatus.MISMATCH:
            continue
        if post_result.introduced_difference is None:
            continue
        guid = post_result.account.guid
        preview_value = preview_introduced.get(guid)
        baseline = preview_value if preview_value is not None else Decimal("0")
        expected = baseline - withheld_amount.get(guid, Decimal("0"))
        if post_result.introduced_difference != expected:
            print(
                f"{parser.prog}: error: post-write reconciliation mismatch; the written "
                "transactions remain in the book (FR-022)",
                file=sys.stderr,
            )
            return EXIT_RECONCILIATION
    total_written = len(batch.transactions) + len(batch.transfer_pairs) + len(batch.categorisations)
    print(f"Wrote {total_written} transaction(s); backup at {batch.backup_path}")
    _print_corrections(batch.corrections, sys.stdout)
    return EXIT_OK


def _unpaired_rows(
    new_rows: Sequence[ImportedTransaction], pairing: TransferPairingResult
) -> tuple[ImportedTransaction, ...]:
    """Every NEW row not claimed by an unambiguous pair (still includes ambiguous ones)."""
    paired = {row for pair in pairing.pairs for row in (pair.row_a, pair.row_b)}
    return tuple(row for row in new_rows if row not in paired)


def _load_rule_set(path: Path | None, accounts: BookAccounts) -> RuleSet | None:
    """Load and validate the rules file at `path`, or None when no `--rules` was given."""
    if path is None:
        return None
    _check_paths([("rules file", path)])
    rules_file = RulesFile.load(path)
    return RuleSet(validate_rules(rules_file.raw_rules, accounts))


def _run_suggest_rules(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Suggest a --rules TOML file from the book's own GnuCash Bayesian data (issue #5).

    Read-only against the book; the only file written is --out, and only once --out's
    existence has been checked (never silently overwritten without --force).
    """
    try:
        _check_paths([("book", args.book)])
        accounts = load_book_accounts(args.book)
        existing = _load_rule_set(args.rules, accounts)
        if args.out.exists() and not args.force:
            raise UsageError(f"{args.out} already exists; pass --force to overwrite it")
        bayes = load_bayes_data(args.book)
        transactions = load_existing_transactions(args.book)
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    suggestions = suggest_rules(bayes, accounts, existing, transactions)
    try:
        args.out.write_text(render_toml(suggestions), encoding="utf-8")
    except OSError as error:
        return _print_run_error(parser, UsageError(f"cannot write {args.out}: {error.strerror}"))
    if not suggestions:
        print("No unambiguous categorisation rules could be suggested from the book's own data.")
        return EXIT_OK
    print(f"Wrote {len(suggestions)} suggested rule(s) to {args.out}; review before use.")
    return EXIT_OK


def _categorise(
    rows: Sequence[ImportedTransaction],
    rule_set: RuleSet | None,
    book: Path,
    accounts: BookAccounts,
    existing: Sequence[ExistingTransaction],
    *,
    use_bayes: bool = True,
) -> tuple[CategorisationOutcome, ...]:
    """Match every row against `rule_set`, then the book's own Bayesian history, or route
    straight to Imbalance (FR-010..FR-012, FR-002..FR-006).

    The Bayesian step only ever runs for a row no rule matched (FR-006), and only when
    `use_bayes` (the `--no-bayes-categorisation` opt-out, FR-008). A row neither matches
    posts to its own account's currency's Imbalance account, never a single book-wide guess
    (`ImbalanceGuids` resolves each currency at most once).
    """
    if not rows:
        return ()
    imbalance_guids = ImbalanceGuids(book)
    cleaned = (
        bayes_clean(load_bayes_data(book), accounts, tuple(existing), date.today())
        if use_bayes
        else {}
    )
    outcomes = []
    for row in rows:
        matched = rule_set.match(row.narrative) if rule_set is not None else None
        bayes_match = (
            bayes_classify(row.narrative, cleaned, accounts)
            if matched is None and use_bayes
            else None
        )
        if matched is not None:
            target_guid = matched.target_account.guid
        elif bayes_match is not None:
            target_guid = bayes_match.target_account.guid
        else:
            target_guid = imbalance_guids.for_currency(row.account.commodity)
        outcomes.append(
            CategorisationOutcome(
                row=row,
                matched_rule=matched,
                target_account_guid=target_guid,
                bayes_match=bayes_match,
            )
        )
    return tuple(outcomes)


def _run_bayes_accuracy(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Retrospectively measure the Bayesian classifier's accuracy against the book (FR-009..
    FR-011, FR-013). Read-only; the book is never touched."""
    try:
        _check_paths([("book", args.book)])
        accounts = load_book_accounts(args.book)
        report = bayes_evaluate(args.book)
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    _print_bayes_accuracy(report, accounts, sys.stdout)
    return EXIT_OK


def _wrong_counts_by_account(
    report: RetrospectiveReport, accounts: BookAccounts
) -> tuple[tuple[str, int], ...]:
    """Count `"wrong"` outcomes by the account the user actually chose (US3/AC2, data-model.md
    "Retrospective accuracy report... breakdown of where it disagreed"), named not numbered
    (FR-017 masking), highest count first, so a user can tell which accounts this method is
    least trustworthy for. An unidentifiable actual account (no non-BANK/CREDIT counter split)
    is grouped separately rather than silently dropped."""
    counts: dict[str, int] = {}
    for outcome in report.outcomes:
        if outcome.outcome != "wrong":
            continue
        account = accounts.by_guid.get(outcome.actual_account_guid or "")
        name = account.full_name if account is not None else "(no identifiable account)"
        counts[name] = counts.get(name, 0) + 1
    return tuple(sorted(counts.items(), key=lambda item: (-item[1], item[0])))


def _print_bayes_accuracy(report: RetrospectiveReport, accounts: BookAccounts, out: TextIO) -> None:
    """Render `report` per contracts/cli.md's `bayes-accuracy` output template (FR-009):
    each count shown as an explicit fraction so a user can read both fractions FR-009
    asks for directly, without computing them (contracts/cli.md, `/speckit-analyze` F2)."""
    print(f"Evaluated:    {report.evaluated_count} transaction(s)", file=out)
    print(
        f"Attempted:    {report.attempted_count} "
        f"({report.attempted_count}/{report.evaluated_count}) — this method would have "
        "proposed something",
        file=out,
    )
    print(
        f"  Correct:    {report.correct_count} "
        f"({report.correct_count}/{report.attempted_count} of attempted)",
        file=out,
    )
    print(
        f"  Wrong:      {report.wrong_count} "
        f"({report.wrong_count}/{report.attempted_count} of attempted)",
        file=out,
    )
    wrong_by_account = _wrong_counts_by_account(report, accounts)
    if wrong_by_account:
        print("  Wrong by account (most often wrong first):", file=out)
        for name, count in wrong_by_account:
            print(f"    {name}: {count}", file=out)
    print(
        f"Declined:     {report.declined_count}  (a real account existed; this method "
        "stayed silent — safe, not wrong)",
        file=out,
    )
    print(
        f"Not comparable: {report.not_comparable_count}  (originally posted to Imbalance, "
        "nothing proposed)",
        file=out,
    )
    if report.too_little_history:
        print(
            "Too few already-categorised transactions to produce a meaningful rate "
            "(fewer than 100).",
            file=out,
        )


def _correction_deltas(
    corrections: Sequence[DuplicateResult],
    existing: Sequence[ExistingTransaction],
    summaries: Sequence[AccountSummary],
) -> tuple[ImportedTransaction, ...]:
    """A synthetic row per correction, carrying only the balance change it will make.

    Lets `reconcile_account` (unchanged, research.md D-001) see the corrected closing
    balance before any write happens: adding `new_amount - old_amount` to the account's
    existing total is exactly what replacing the matched split's amount would do.

    Skipped when the matched transaction's own date falls after that account's export
    window (`summary.latest`): the amount-mismatch tier allows up to
    `POSSIBLE_DUPLICATE_DAYS` of date drift, so the matched transaction can legitimately
    sit outside the window `reconcile_account`'s own `_book_balance(through=...)` uses —
    in that case the correction never affects the closing balance being previewed.
    """
    by_guid = {transaction.guid: transaction for transaction in existing}
    latest_by_account = {summary.account.guid: summary.latest for summary in summaries}
    deltas = []
    for result in corrections:
        transaction = by_guid.get(result.matched_transaction_guid or "")
        export_end_date = latest_by_account.get(result.incoming.account.guid)
        if transaction is not None and export_end_date is not None:
            if transaction.date > export_end_date:
                continue
        deltas.append(
            replace(
                result.incoming, amount=result.incoming.amount - result.matched_splits[0].amount
            )
        )
    return tuple(deltas)


def _print_corrections(corrections: Sequence[DuplicateResult], out: TextIO) -> None:
    """Name every corrected account with its old and new amount (FR-010)."""
    for result in corrections:
        old = result.matched_splits[0].amount
        new = result.incoming.amount
        print(
            f"  corrected {result.incoming.account.full_name}: "
            f"{format_currency(old)} -> {format_currency(new)}",
            file=out,
        )


def _run_reconcile(
    parser: argparse.ArgumentParser, args: argparse.Namespace, result: RunResult
) -> int:
    """Preview, then (with --apply) mark only tool-imported matched splits reconciled.

    Option B (D-004, FR-007): never amends an existing hand-entered split. Apply proceeds
    per account only when that account's reconciled balance would agree exactly with the
    bank closing balance once the matched splits are marked (FR-024).
    """
    try:
        existing = load_existing_transactions(args.book)
        duplicates = detect_duplicates(result.records, existing)
        _accepted_duplicate_targets(args.accept_possible_duplicate, duplicates)
    except (UsageError, DataError) as error:
        return _print_run_error(parser, error)
    candidates = tool_imported_matches(duplicates)
    print_result(result, len(args.exports), sys.stdout)
    print(file=sys.stdout)
    any_mismatch = False
    to_mark: dict[AccountSummary, tuple[ExistingSplit, ...]] = {}
    for summary in result.summaries:
        account_candidates = tuple(
            split for split in candidates if split.account_guid == summary.account.guid
        )
        if summary.closing_balance is None:
            print(f"{summary.account.full_name}: reconciliation unavailable", file=sys.stdout)
            continue
        balance = reconciled_balance(existing, summary.account, account_candidates)
        if balance == summary.closing_balance:
            print(
                f"{summary.account.full_name}: AGREE, {len(account_candidates)} split(s) to "
                "mark reconciled",
                file=sys.stdout,
            )
            if account_candidates:
                to_mark[summary] = account_candidates
        else:
            any_mismatch = True
            print(
                f"{summary.account.full_name}: MISMATCH, reconciled balance "
                f"{_money(balance)} vs bank closing {_money(summary.closing_balance)}",
                file=sys.stdout,
            )
    if any_mismatch:
        print(
            f"{parser.prog}: error: reconciled balance disagrees with the bank closing "
            "balance (FR-024)",
            file=sys.stderr,
        )
        return EXIT_RECONCILIATION
    if not args.apply:
        return EXIT_OK
    if not to_mark:
        print("No splits to mark reconciled.")
        return EXIT_OK
    marked = 0
    backup = None
    try:
        for summary, splits in to_mark.items():
            backup, _data = mark_imported_reconciled(
                args.book, tuple(split.guid for split in splits), summary.latest
            )
            marked += len(splits)
    except UsageError as error:
        print(f"{parser.prog}: error: {error}", file=sys.stderr)
        return error.exit_code
    print(f"Marked {marked} split(s) reconciled; backup at {backup}")
    return EXIT_OK


def _reconcile_all(
    summaries: Sequence[AccountSummary],
    existing: Sequence[ExistingTransaction],
    to_write: Sequence[ImportedTransaction],
) -> list[ReconciliationResult]:
    return [
        reconcile_account(
            summary.account,
            existing,
            tuple(row for row in to_write if row.account.guid == summary.account.guid),
            opening_bank=summary.opening_balance,
            closing_bank=summary.closing_balance,
            export_start_date=summary.earliest,
            export_end_date=summary.latest,
        )
        for summary in summaries
    ]


def _blocking_mismatch(reconciliations: Sequence[ReconciliationResult]) -> bool:
    """Whether the proposed import introduces a mismatch that blocks `--apply` (FR-011, D-003).

    A preexisting mismatch the import does not worsen never blocks; neither does an
    unavailable check (no balance column in the format).
    """
    return any(
        result.status is ReconciliationStatus.MISMATCH
        and result.introduced_difference not in (None, Decimal("0"))
        for result in reconciliations
    )


def _blocking_account_guids(reconciliations: Sequence[ReconciliationResult]) -> frozenset[str]:
    """The guids of every account whose proposed rows would introduce a new mismatch.

    Same condition as `_blocking_mismatch`, but naming each account rather than only
    answering "any" of them, so `--skip-unreconciled-accounts` can exclude just these
    accounts' rows from the write instead of blocking the whole run.
    """
    return frozenset(
        result.account.guid
        for result in reconciliations
        if result.status is ReconciliationStatus.MISMATCH
        and result.introduced_difference not in (None, Decimal("0"))
    )


def _print_skipped_accounts(
    reconciliations: Sequence[ReconciliationResult], blocked: frozenset[str], out: TextIO
) -> None:
    """Name every account `--skip-unreconciled-accounts` is excluding from this run's write."""
    print(file=out)
    print(
        "Skipping accounts with an unresolved reconciliation mismatch "
        "(--skip-unreconciled-accounts): not importing their rows this run:",
        file=out,
    )
    for result in reconciliations:
        if result.account.guid in blocked:
            print(f"  {result.account.full_name}", file=out)


def read_exports(
    exports: Sequence[Path],
    book: Path,
    *,
    formats: Path | None = None,
    format_name: str | None = None,
    account: str | None = None,
) -> RunResult:
    """Read every export, map its accounts against the book and summarise.

    Follows the validation order of data-model.md: paths, the formats file, each file's
    format, one format across files, rows, then mapping and balances. Every problem found at
    one step is reported together.
    """
    paths = [("export", export) for export in exports] + [("book", book)]
    _check_paths(paths + ([("formats file", formats)] if formats is not None else []))
    registry = FormatRegistry.load(formats)
    named = _named_format(registry, format_name)
    fmt = _one_format(registry, named, exports)
    if fmt.account_column is not None and account is not None:
        raise UsageError(
            f"{ACCOUNT_OPTION}: format {fmt.name} has an account column, so each row's account "
            "comes from the export; leave out --account"
        )
    if fmt.account_column is None and len(exports) > 1:
        message = (
            f"format {fmt.name} has no account column, so a run takes one file; got {len(exports)}"
        )
        raise DataError([Problem(message)])
    rows: list[ExportRow] = []
    problems: list[Problem] = []
    for export in exports:
        parsed = read_export(export, fmt)
        log.debug("read %d rows, %d problems", len(parsed.rows), len(parsed.problems))
        rows.extend(parsed.rows)
        problems.extend(parsed.problems)
    accounts = load_book_accounts(book)
    mappings: dict[str | None, AccountMapping]
    if fmt.account_column is None:
        try:
            mappings = {None: resolve_named(account, accounts)}
        except DataError as error:
            raise DataError([*problems, *error.problems]) from error
    else:
        values = dict.fromkeys(row.account_value for row in rows)
        mappings = {value: resolve_account(value or "", accounts) for value in values}
    return summarise(rows, mappings, fmt, files=exports, earlier=problems)


def _check_paths(paths: Sequence[tuple[str, Path]]) -> None:
    """Raise UsageError for the first path that does not exist or cannot be opened (FR-015)."""
    for kind, path in paths:
        try:
            # Only checking that the path opens; nothing is read here.
            path.open("rb").close()
        except OSError as error:
            raise UsageError(f"cannot open {kind} {path}: {error.strerror}") from error


def _named_format(registry: FormatRegistry, name: str | None) -> ExportFormat | None:
    if name is None:
        return None
    fmt = registry.get(name)
    if fmt is None:
        supported = ", ".join(registry.names)
        raise UsageError(f'--format: unknown format "{name}"; supported formats: {supported}')
    return fmt


def _one_format(
    registry: FormatRegistry, named: ExportFormat | None, exports: Sequence[Path]
) -> ExportFormat:
    """Work out each file's format and check that they are all the same (FR-002, FR-018)."""
    found: list[tuple[Path, ExportFormat]] = []
    problems: list[Problem] = []
    for export in exports:
        try:
            found.append((export, _file_format(registry, named, export)))
        except DataError as error:
            problems.extend(error.problems)
    if problems:
        raise DataError(problems)
    if len({fmt.name for _, fmt in found}) > 1:
        raise DataError(
            Problem(f"in format {fmt.name}; all files in a run must share one format", file=export)
            for export, fmt in found
        )
    return found[0][1]


def _file_format(
    registry: FormatRegistry, named: ExportFormat | None, export: Path
) -> ExportFormat:
    header = read_header(export)
    if not header:
        raise DataError([Problem("the file is empty; format not recognised", file=export)])
    if named is None:
        return registry.recognise(header, export)
    missing = named.missing_columns(header)
    if missing:
        message = f"missing columns for format {named.name}: {', '.join(missing)}"
        raise DataError([Problem(message, file=export)])
    return named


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


def _mask_tail(value: str | None) -> str:
    """Mask an online_id or similar bank identifier, keeping only its last 4 characters."""
    return NOT_AVAILABLE if not value else f"{ELLIPSIS}{value[-4:]}"


def _parse_accept_target(value: str) -> tuple[Path, int]:
    file_part, _, line_part = value.rpartition(":")
    if not file_part or not line_part.isdigit():
        raise UsageError(f"--accept-possible-duplicate: expected SOURCE_FILE:LINE, got {value!r}")
    return Path(file_part), int(line_part)


def _accepted_duplicate_targets(
    accepted: Sequence[str], duplicates: Sequence[DuplicateResult]
) -> frozenset[tuple[Path, int]]:
    """Validate each `--accept-possible-duplicate` target against this run's possible duplicates.

    Raises UsageError (exit 2) for a target that does not match a possible duplicate the run
    just reported (contracts/cli.md).
    """
    possible_targets = {
        (result.incoming.source_file, result.incoming.source_line)
        for result in duplicates
        if result.classification is DuplicateClassification.POSSIBLE_DUPLICATE
    }
    targets = frozenset(_parse_accept_target(value) for value in accepted)
    for file, line in targets:
        if (file, line) not in possible_targets:
            raise UsageError(
                f"--accept-possible-duplicate {file}:{line} does not match a possible "
                "duplicate reported by this run"
            )
    return targets


def _print_classification_counts(duplicates: Sequence[DuplicateResult], out: TextIO) -> None:
    counts = Counter(result.classification for result in duplicates)
    for classification in DuplicateClassification:
        print(f"{classification.value}: {counts.get(classification, 0)}", file=out)


def _print_possible_duplicates(duplicates: Sequence[DuplicateResult], out: TextIO) -> None:
    possible = [
        result
        for result in duplicates
        if result.classification is DuplicateClassification.POSSIBLE_DUPLICATE
    ]
    if not possible:
        return
    print(file=out)
    print("Possible duplicates (accept with --accept-possible-duplicate FILE:LINE):", file=out)
    for result in possible:
        row = result.incoming
        matched = result.matched_splits[0] if result.matched_splits else None
        online_id = _mask_tail(matched.online_id if matched else None)
        print(
            f"  {row.source_file}:{row.source_line}  {row.date.isoformat()}  "
            f"{format(row.amount, 'f')}  {row.narrative}  online_id {online_id}",
            file=out,
        )


def _print_amount_mismatches(duplicates: Sequence[DuplicateResult], out: TextIO) -> None:
    mismatches = [
        result
        for result in duplicates
        if result.classification is DuplicateClassification.AMOUNT_MISMATCH
    ]
    if not mismatches:
        return
    print(file=out)
    print(
        "Amount mismatches (--allow-imbalance-adjustment corrects the existing split):",
        file=out,
    )
    for result in mismatches:
        row = result.incoming
        old = format_currency(result.matched_splits[0].amount)
        new = format_currency(row.amount)
        print(
            f"  {row.account.full_name}  old {old} -> new {new}  "
            f"({row.source_file}:{row.source_line}  {row.date.isoformat()}  {row.narrative!r})",
            file=out,
        )


def _print_mismapped_accounts(
    duplicates: Sequence[DuplicateResult], out: TextIO, accounts: Mapping[str, BookAccount]
) -> None:
    mismapped = [
        result
        for result in duplicates
        if result.classification is DuplicateClassification.NEW
        and result.reason == CROSS_ACCOUNT_BANK_ID_REASON
    ]
    if not mismapped:
        return
    print(file=out)
    print("Probable account mis-mappings (bank id matches a split elsewhere):", file=out)
    for result in mismapped:
        row = result.incoming
        other = accounts.get(result.matched_splits[0].account_guid)
        other_name = other.full_name if other is not None else NOT_AVAILABLE
        print(
            f"  {row.source_file}:{row.source_line}  {row.date.isoformat()}  "
            f"{row.narrative}  mapped to {row.account.full_name}, "
            f"bank id also on a split in {other_name}",
            file=out,
        )


def print_duplicate_preview(
    duplicates: Sequence[DuplicateResult],
    out: TextIO,
    accounts: Mapping[str, BookAccount] = MappingProxyType({}),
) -> None:
    """Print per-classification counts, then each possible duplicate's source file and line.

    Account numbers never appear beyond ImportedTransaction.last4; a matched split's online_id
    is masked to its last 4 characters (contracts/cli.md, FR-008). `accounts` (by guid) names
    the other account in a probable mis-mapping warning; the account's own full name is not
    privacy-sensitive, only its online_id and number are.
    """
    print(file=out)
    _print_classification_counts(duplicates, out)
    _print_possible_duplicates(duplicates, out)
    _print_amount_mismatches(duplicates, out)
    _print_mismapped_accounts(duplicates, out, accounts)


def print_transfer_preview(result: TransferPairingResult, out: TextIO) -> None:
    """Print every unambiguous pair and every ambiguous candidate (FR-006).

    Every row here carries only its masked `last4` and full account name, never a raw
    account number or `online_id` (contracts/cli.md, FR-017): nothing further needs masking.
    """
    if not result.pairs and not result.ambiguous:
        return
    print(file=out)
    if result.pairs:
        print("Transfer pairs:", file=out)
        for pair in result.pairs:
            print(f"  {_transfer_pair_line(pair)}", file=out)
    if result.ambiguous:
        print("Ambiguous transfer candidates:", file=out)
        for row in result.ambiguous:
            print(f"  {_transfer_candidate_line(row)}", file=out)


def _transfer_pair_line(pair: TransferPair) -> str:
    a, b = pair.row_a, pair.row_b
    amount = format_currency(abs(a.amount))
    return (
        f"{a.account.full_name} {a.date.isoformat()} <-> "
        f"{b.account.full_name} {b.date.isoformat()}  {amount}"
    )


def _transfer_candidate_line(row: ImportedTransaction) -> str:
    amount = format_currency(abs(row.amount))
    return (
        f"{row.source_file}:{row.source_line}  {row.account.full_name}  "
        f"{row.date.isoformat()}  {amount}"
    )


def print_categorisation_preview(outcomes: Sequence[CategorisationOutcome], out: TextIO) -> None:
    """Name every rule match, then report the uncategorised count (FR-013, FR-014).

    Rule patterns and target account names are shown in full: the user's own configuration,
    not bank data (contracts/cli.md, FR-017).
    """
    if not outcomes:
        return
    print(file=out)
    matched = [outcome for outcome in outcomes if outcome.matched_rule is not None]
    if matched:
        print("Rule matches:", file=out)
        for outcome in matched:
            rule = outcome.matched_rule
            if rule is None:  # pragma: no cover - matched is already filtered to non-None
                continue
            print(
                f"  {outcome.row.source_file}:{outcome.row.source_line}  "
                f'{outcome.row.narrative}  matched "{rule.pattern}" -> '
                f"{rule.target_account.full_name}",
                file=out,
            )
    bayes_matched = [
        outcome
        for outcome in outcomes
        if outcome.matched_rule is None and outcome.bayes_match is not None
    ]
    if bayes_matched:
        print("Bayes matches (book's own learned history):", file=out)
        for outcome in bayes_matched:
            match = outcome.bayes_match
            if match is None:  # pragma: no cover - bayes_matched is already filtered
                continue
            print(
                f"  {outcome.row.source_file}:{outcome.row.source_line}  "
                f"{outcome.row.narrative}  -> {match.target_account.full_name}  "
                f"(leads {match.score} to {match.runner_up_score})",
                file=out,
            )
    uncategorised = sum(
        1 for outcome in outcomes if outcome.matched_rule is None and outcome.bayes_match is None
    )
    print(f"Uncategorised (no rule, no transfer pair): {uncategorised}", file=out)


def _rows_to_write(
    duplicates: Sequence[DuplicateResult], accepted: frozenset[tuple[Path, int]]
) -> tuple[ImportedTransaction, ...]:
    """The rows an apply would write: every NEW row, plus accepted possible duplicates."""
    return tuple(
        result.incoming
        for result in duplicates
        if result.classification is DuplicateClassification.NEW
        or (result.incoming.source_file, result.incoming.source_line) in accepted
    )


def print_reconciliation_preview(results: Sequence[ReconciliationResult], out: TextIO) -> None:
    """Print each mapped account's opening/closing reconciliation (contracts/cli.md, FR-010).

    A preexisting mismatch is labelled separately from one the proposed rows would introduce
    (FR-011, D-003): apply may still proceed when `introduced_difference` is zero.
    """
    print(file=out)
    for result in results:
        if result.status is ReconciliationStatus.UNAVAILABLE:
            print(f"{result.account.full_name}: reconciliation unavailable", file=out)
            continue
        print(
            f"{result.account.full_name}: {result.status.value}, difference "
            f"{_money(result.difference)}",
            file=out,
        )
        if result.preexisting_difference not in (None, Decimal("0")):
            print(
                f"  preexisting difference {_money(result.preexisting_difference)}, "
                f"introduced {_money(result.introduced_difference)}",
                file=out,
            )
