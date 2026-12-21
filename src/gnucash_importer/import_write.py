"""Safe GnuCash XML import and reconciled-state updates."""

import gzip
import io
import os
import re
import shutil
import uuid
from datetime import date
from decimal import Decimal
from math import gcd
from pathlib import Path
from tempfile import NamedTemporaryFile
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

from gnucash_importer.errors import UsageError
from gnucash_importer.models import (
    DEFAULT_CURRENCY,
    CategorisationOutcome,
    DuplicateResult,
    ImportBatch,
    ImportedTransaction,
    TransferPair,
)

GZIP_MAGIC = b"\x1f\x8b"
_GNC_ACCOUNT = "{http://www.gnucash.org/XML/gnc}account"
_GNC_TRANSACTION = "{http://www.gnucash.org/XML/gnc}transaction"
_GNC_TEMPLATE_TRANSACTIONS = "{http://www.gnucash.org/XML/gnc}template-transactions"
_ACT_NAME = "{http://www.gnucash.org/XML/act}name"
_ACT_ID = "{http://www.gnucash.org/XML/act}id"
_ACT_COMMODITY = "{http://www.gnucash.org/XML/act}commodity"
_CMDTY_SPACE = "{http://www.gnucash.org/XML/cmdty}space"
_CMDTY_ID = "{http://www.gnucash.org/XML/cmdty}id"


def _guid() -> str:
    return uuid.uuid4().hex


def _fraction(value: Decimal) -> str:
    if not value.is_finite():
        raise ValueError("amount must be a finite Decimal")
    sign, digits, decimal_exponent = value.as_tuple()
    exponent = int(decimal_exponent)
    coefficient = 0
    for digit in digits:
        coefficient = coefficient * 10 + digit
    if exponent >= 0:
        numerator = coefficient * (10**exponent)
        denominator = 1
    else:
        numerator = coefficient
        denominator = 10 ** (-exponent)
    if sign:
        numerator = -numerator
    divisor = gcd(numerator, denominator)
    return f"{numerator // divisor}/{denominator // divisor}"


def is_gnucash_locked(path: Path) -> bool:
    """Return whether a GnuCash lock marker exists for a book."""
    candidates = (
        Path(f"{path}.lock"),
        Path(f"{path}.LCK"),
        Path(f"{path}.lock"),
        Path(f"{path}.LOCK"),
    )
    return any(candidate.exists() for candidate in candidates)


def backup_book(path: Path) -> Path:
    """Copy a book to a sibling backup before apply."""
    counter = 1
    while True:
        backup = path.with_name(f"{path.name}.bak{counter}")
        if not backup.exists():
            shutil.copy2(path, backup)
            return backup
        counter += 1


def atomic_replace(path: Path, data: bytes) -> None:
    """Replace a book atomically in the book's own directory."""
    path = path.resolve()
    temp: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            temp = Path(handle.name)
        os.replace(temp, path)  # NOSONAR python:S7632
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def find_imbalance_guid(path: Path, currency: tuple[str, str]) -> str:
    """Find the book's Imbalance account for `currency`, GnuCash's own per-currency split.

    GnuCash creates one `Imbalance-<CODE>` account per commodity it ever balances a
    transaction in; posting a row to the wrong one would silently record it in the wrong
    currency, so the match is on the Imbalance account's own `<act:commodity>`, never on
    name alone.
    """
    data = _read_xml(path)
    stop_tags = {_GNC_TRANSACTION, _GNC_TEMPLATE_TRANSACTIONS}
    try:
        for event, element in iterparse(io.BytesIO(data.encode("utf-8")), events=("start", "end")):
            if event == "start":
                if element.tag in stop_tags:
                    break
                continue
            if element.tag == _GNC_ACCOUNT:
                name = element.findtext(_ACT_NAME, default="")
                guid = str(element.findtext(_ACT_ID, default="")).strip()
                is_match = name.startswith("Imbalance") and _element_commodity(element) == currency
                if is_match and guid:
                    return guid
                element.clear()
    except (ParseError, DefusedXmlException) as error:
        raise UsageError("not a GnuCash XML book") from error
    raise UsageError(
        f"no Imbalance account for currency {currency[1]} found; open the book in GnuCash "
        f"and post one transaction in {currency[1]} so it creates Imbalance-{currency[1]}"
    )


def _element_commodity(element: Element) -> tuple[str, str]:
    commodity = element.find(_ACT_COMMODITY)
    if commodity is None:
        return DEFAULT_CURRENCY
    space = (commodity.findtext(_CMDTY_SPACE, default="") or "").strip()
    commodity_id = (commodity.findtext(_CMDTY_ID, default="") or "").strip()
    return (space, commodity_id) if space and commodity_id else DEFAULT_CURRENCY


class ImbalanceGuids:
    """Caches each currency's Imbalance account GUID, looked up at most once per currency."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._cache: dict[tuple[str, str], str] = {}

    def for_currency(self, currency: tuple[str, str]) -> str:
        if currency not in self._cache:
            self._cache[currency] = find_imbalance_guid(self._path, currency)
        return self._cache[currency]


def _read_xml(path: Path) -> str:
    path = path.resolve()
    raw = path.read_bytes()  # NOSONAR python:S7632
    if raw.startswith(GZIP_MAGIC):
        return gzip.decompress(raw).decode("utf-8")
    return raw.decode("utf-8")


def _transfer_split_xml(split_guid: str, amount: str, row: ImportedTransaction) -> str:
    online_slot = ""
    if row.bank_id:
        online_slot = (
            "      <split:slots>\n"
            "        <slot>\n"
            "          <slot:key>online_id</slot:key>\n"
            f'          <slot:value type="string">{_xml_escape(row.bank_id)}</slot:value>\n'
            "        </slot>\n"
            "      </split:slots>\n"
        )
    return (
        "    <trn:split>\n"
        f'      <split:id type="guid">{split_guid}</split:id>\n'
        "      <split:reconciled-state>n</split:reconciled-state>\n"
        f"      <split:value>{amount}</split:value>\n"
        f"      <split:quantity>{amount}</split:quantity>\n"
        f'      <split:account type="guid">{row.account.guid}</split:account>\n'
        f"{online_slot}"
        "    </trn:split>\n"
    )


def _transaction_header_xml(date_text: str, narrative: str, currency: tuple[str, str]) -> str:
    transaction_guid = _guid()
    currency_space, currency_id = currency
    return (
        '<gnc:transaction version="2.0.0">\n'
        f'  <trn:id type="guid">{transaction_guid}</trn:id>\n'
        "  <trn:currency>\n"
        f"    <cmdty:space>{_xml_escape(currency_space)}</cmdty:space>\n"
        f"    <cmdty:id>{_xml_escape(currency_id)}</cmdty:id>\n"
        "  </trn:currency>\n"
        "  <trn:date-posted>\n"
        f"    <ts:date>{date_text} 00:00:00 +0000</ts:date>\n"
        "  </trn:date-posted>\n"
        "  <trn:date-entered>\n"
        f"    <ts:date>{date_text} 00:00:00 +0000</ts:date>\n"
        "  </trn:date-entered>\n"
        f"  <trn:description>{_xml_escape(narrative)}</trn:description>\n"
        "  <trn:splits>\n"
    )


def _transaction_xml(row: ImportedTransaction, counter_guid: str, currency: tuple[str, str]) -> str:
    """One transaction with `row`'s own split and a balancing split at `counter_guid`.

    `counter_guid` is Imbalance for an uncategorised row, or a rule's resolved account for
    a rule-routed one (research.md D-005) — the split structure is otherwise identical.
    """
    bank_amount = _fraction(row.amount)
    counter_amount = _fraction(-row.amount)
    return (
        _transaction_header_xml(row.date.isoformat(), row.narrative, currency)
        + _transfer_split_xml(_guid(), bank_amount, row)
        + "    <trn:split>\n"
        f'      <split:id type="guid">{_guid()}</split:id>\n'
        "      <split:reconciled-state>n</split:reconciled-state>\n"
        f"      <split:value>{counter_amount}</split:value>\n"
        f"      <split:quantity>{counter_amount}</split:quantity>\n"
        f'      <split:account type="guid">{counter_guid}</split:account>\n'
        "    </trn:split>\n"
        "  </trn:splits>\n"
        "</gnc:transaction>\n"
    )


def _transfer_transaction_xml(
    row_a: ImportedTransaction, row_b: ImportedTransaction, currency: tuple[str, str]
) -> str:
    """One transaction with a real-account split for each leg of a transfer pair.

    No Imbalance split at all (research.md D-005); each split still carries its own row's
    `online_id` slot when that row has a `bank_id`, unchanged from `_transaction_xml`.
    """
    return (
        _transaction_header_xml(row_a.date.isoformat(), row_a.narrative, currency)
        + _transfer_split_xml(_guid(), _fraction(row_a.amount), row_a)
        + _transfer_split_xml(_guid(), _fraction(row_b.amount), row_b)
        + "  </trn:splits>\n"
        "</gnc:transaction>\n"
    )


def _xml_escape(value: str) -> str:
    return (
        value.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _correct_split_amount(xml: str, split_guid: str, new_amount: Decimal) -> str:
    """Rewrite one split's `<split:value>`/`<split:quantity>` text in place (research.md D-003).

    Mirrors `mark_imported_reconciled`'s technique exactly: split guids are unique across the
    book, so the match is not scoped to a transaction.
    """
    new_fraction = _fraction(new_amount)
    pattern = (
        rf'(<trn:split>\s*<split:id type="guid">{re.escape(split_guid)}</split:id>.*?)'
        r"<split:value>[^<]*</split:value>\s*<split:quantity>[^<]*</split:quantity>"
        r"(.*?</trn:split>)"
    )
    xml, count = re.subn(
        pattern,
        lambda match: (
            match.group(1) + f"<split:value>{new_fraction}</split:value>\n"
            f"      <split:quantity>{new_fraction}</split:quantity>" + match.group(2)
        ),
        xml,
        count=1,
        flags=re.DOTALL,
    )
    if count == 0:
        raise UsageError("matched split not found for amount-mismatch correction")
    return xml


def _insert_imbalance_split(
    xml: str, transaction_guid: str, imbalance_guid: str, amount: Decimal, memo: str
) -> str:
    """Insert one new, review-flagged Imbalance split into the matched transaction (D-003)."""
    fraction = _fraction(amount)
    split_xml = (
        "    <trn:split>\n"
        f'      <split:id type="guid">{_guid()}</split:id>\n'
        "      <split:reconciled-state>n</split:reconciled-state>\n"
        f"      <split:memo>{_xml_escape(memo)}</split:memo>\n"
        f"      <split:value>{fraction}</split:value>\n"
        f"      <split:quantity>{fraction}</split:quantity>\n"
        f'      <split:account type="guid">{imbalance_guid}</split:account>\n'
        "    </trn:split>\n"
    )
    pattern = (
        rf'(<gnc:transaction version="2\.0\.0">\s*<trn:id type="guid">'
        rf"{re.escape(transaction_guid)}</trn:id>.*?)"
        r"(</trn:splits>\s*</gnc:transaction>)"
    )
    xml, count = re.subn(
        pattern,
        lambda match: match.group(1) + split_xml + match.group(2),
        xml,
        count=1,
        flags=re.DOTALL,
    )
    if count == 0:
        raise UsageError("matched transaction not found for amount-mismatch correction")
    return xml


def format_currency(value: Decimal) -> str:
    """Render a currency amount with at least 2 decimal places (book values may lose them).

    A book-derived `Decimal` can come back as a bare integer (`Decimal("100")` for a
    fraction of `10000/100`) once the numerator and denominator are divided down; display
    text always wants the usual 2-decimal-place currency form. An amount already carrying
    more precision (e.g. sub-cent) is left exactly as-is. Shared with `cli.py` so the
    dry-run preview and the post-apply correction summary round the same way.
    """
    exponent = value.as_tuple().exponent
    if isinstance(exponent, int) and exponent > -2:
        value = value.quantize(Decimal("0.01"))
    return format(value, "f")


def _apply_corrections(
    xml: str, corrections: tuple[DuplicateResult, ...], imbalance_guids: ImbalanceGuids
) -> str:
    """Correct every `AMOUNT_MISMATCH` split and add its review-flagged Imbalance split.

    The inserted rebalancing split is always in the corrected account's own currency
    (`correction.incoming.account.commodity`), never a book-wide guess.
    """
    for correction in corrections:
        old_amount = correction.matched_splits[0].amount
        new_amount = correction.incoming.amount
        imbalance_amount = old_amount - new_amount
        memo = (
            "Import adjustment - needs review: corrected from "
            f"{format_currency(old_amount)} to {format_currency(new_amount)}"
        )
        imbalance_guid = imbalance_guids.for_currency(correction.incoming.account.commodity)
        xml = _correct_split_amount(xml, correction.matched_splits[0].guid, new_amount)
        xml = _insert_imbalance_split(
            xml,
            correction.matched_transaction_guid or "",
            imbalance_guid,
            imbalance_amount,
            memo,
        )
    return xml


def correct_amount_mismatches(
    path: Path, corrections: tuple[DuplicateResult, ...]
) -> tuple[Path, bytes]:
    """Correct each matched split in place and add its review-flagged Imbalance split.

    Standalone entry point (own backup + atomic replace), proven round-trip-safe on its own
    (FR-004, FR-005); `apply_import`/`apply_batch` reuse the same splice to combine a run's
    corrections and new rows into one backup + atomic replace (FR-008, research.md D-003).
    """
    path = path.resolve()
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before --apply")
    if not corrections:
        return path, path.read_bytes()  # NOSONAR python:S7632
    imbalance_guids = ImbalanceGuids(path)
    raw = path.read_bytes()  # NOSONAR python:S7632
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    xml = _apply_corrections(xml, corrections, imbalance_guids)
    data = gzip.compress(xml.encode("utf-8")) if compressed else xml.encode("utf-8")
    backup = backup_book(path)
    atomic_replace(path, data)
    return backup, data


def apply_import(
    path: Path,
    rows: tuple[ImportedTransaction, ...] = (),
    corrections: tuple[DuplicateResult, ...] = (),
    transfer_pairs: tuple[TransferPair, ...] = (),
    categorisations: tuple[CategorisationOutcome, ...] = (),
) -> tuple[Path, bytes]:
    """Back up and atomically write corrections and new transactions to one book.

    `rows` always posts to Imbalance, unchanged since before this feature; `transfer_pairs`
    writes two real-account splits each (research.md D-005); `categorisations` posts to each
    outcome's resolved account (its rule's, or Imbalance when none matched). Every
    transaction is written in its own row's account's currency, and any Imbalance split
    used is that same currency's own Imbalance account, never a single book-wide guess. All
    kinds of write share one backup + atomic replace (FR-008, research.md D-003): a failed
    run never leaves the book partially written.
    """
    path = path.resolve()
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before --apply")
    if not any((rows, corrections, transfer_pairs, categorisations)):
        return path, path.read_bytes()  # NOSONAR python:S7632
    imbalance_guids = ImbalanceGuids(path)
    raw = path.read_bytes()  # NOSONAR python:S7632
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    if corrections:
        xml = _apply_corrections(xml, corrections, imbalance_guids)
    new_transaction_count = len(rows) + len(transfer_pairs) + len(categorisations)
    if new_transaction_count:
        insertion = "".join(
            _transaction_xml(
                row, imbalance_guids.for_currency(row.account.commodity), row.account.commodity
            )
            for row in rows
        )
        insertion += "".join(
            _transfer_transaction_xml(pair.row_a, pair.row_b, pair.row_a.account.commodity)
            for pair in transfer_pairs
        )
        insertion += "".join(
            _transaction_xml(
                outcome.row, outcome.target_account_guid, outcome.row.account.commodity
            )
            for outcome in categorisations
        )
        template = xml.find("<gnc:template-transactions>")
        closing = xml.find("</gnc:book>")
        position = template if template >= 0 else closing
        if position < 0:
            raise UsageError("not a GnuCash XML book")
        xml = f"{xml[:position]}{insertion}{xml[position:]}"
        count = re.search(
            r'<gnc:count-data cd:type="transaction">(\d+)</gnc:count-data>',
            xml,
        )
        if count is not None:
            old = int(count.group(1))
            xml = xml[: count.start(1)] + str(old + new_transaction_count) + xml[count.end(1) :]
    data = gzip.compress(xml.encode("utf-8")) if compressed else xml.encode("utf-8")
    backup = backup_book(path)
    atomic_replace(path, data)
    return backup, data


def mark_imported_reconciled(
    path: Path,
    matched_split_ids: tuple[str, ...],
    statement_date: date,
) -> tuple[Path, bytes]:
    """Mark only tool-imported split ids reconciled to the statement date."""
    path = path.resolve()
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before reconcile")
    raw = path.read_bytes()  # NOSONAR python:S7632
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    for split_id in matched_split_ids:
        pattern = (
            rf'(<trn:split>\s*<split:id type="guid">{re.escape(split_id)}</split:id>.*?)'
            r"<split:reconciled-state>[^<]*</split:reconciled-state>"
            r"(.*?)"
            r"</trn:split>"
        )
        xml = re.sub(
            pattern,
            lambda match: (
                match.group(1)
                + "<split:reconciled-state>y</split:reconciled-state>"
                + match.group(2)
                + f"<split:reconcile-date><ts:date>{statement_date.isoformat()} "
                "00:00:00 +0000</ts:date></split:reconcile-date></trn:split>"
            ),
            xml,
            count=1,
            flags=re.DOTALL,
        )
    data = gzip.compress(xml.encode("utf-8")) if compressed else xml.encode("utf-8")
    backup = backup_book(path)
    atomic_replace(path, data)
    return backup, data


def apply_batch(
    path: Path,
    exports: tuple[Path, ...],
    new_rows: tuple[ImportedTransaction, ...] = (),
    accepted_possible_duplicates: tuple[ImportedTransaction, ...] = (),
    corrections: tuple[DuplicateResult, ...] = (),
    transfer_pairs: tuple[TransferPair, ...] = (),
    categorisations: tuple[CategorisationOutcome, ...] = (),
) -> ImportBatch:
    """Write `new_rows`, the accepted possible duplicates and any corrections in one run.

    `transfer_pairs` and `categorisations` are this feature's own routing for `NEW` rows
    (research.md D-001): a caller that uses them passes an empty `new_rows`, since every
    `NEW` row is accounted for by exactly one of the three. `ImportBatch.transactions`/
    `.corrections` and `.backup_path` stay empty/None when there was nothing to write
    (research.md D-003, D-005; FR-007, FR-008).
    """
    rows = new_rows + accepted_possible_duplicates
    backup, _data = apply_import(path, rows, corrections, transfer_pairs, categorisations)
    wrote_anything = bool(rows or corrections or transfer_pairs or categorisations)
    return ImportBatch(
        exports=exports,
        new_rows=new_rows,
        accepted_possible_duplicates=accepted_possible_duplicates,
        transactions=rows,
        corrections=corrections,
        transfer_pairs=transfer_pairs,
        categorisations=categorisations,
        backup_path=backup if wrote_anything else None,
    )
