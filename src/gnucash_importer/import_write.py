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
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

from gnucash_importer.errors import UsageError
from gnucash_importer.models import ImportBatch, ImportedTransaction

GZIP_MAGIC = b"\x1f\x8b"
DEFAULT_CURRENCY = ("CURRENCY", "AUD")
_GNC_ACCOUNT = "{http://www.gnucash.org/XML/gnc}account"
_GNC_TRANSACTION = "{http://www.gnucash.org/XML/gnc}transaction"
_GNC_TEMPLATE_TRANSACTIONS = "{http://www.gnucash.org/XML/gnc}template-transactions"
_ACT_NAME = "{http://www.gnucash.org/XML/act}name"
_ACT_ID = "{http://www.gnucash.org/XML/act}id"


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
        os.replace(temp, path)  # NOSONAR: local operator-selected; unrestricted by design.
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def find_imbalance_guid(path: Path) -> str:
    """Find an existing Imbalance account GUID; create a placeholder value is not supported."""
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
                if name.startswith("Imbalance") and guid:
                    return guid
                element.clear()
    except (ParseError, DefusedXmlException) as error:
        raise UsageError("not a GnuCash XML book") from error
    raise UsageError("no GnuCash Imbalance account found; create an Imbalance account first")


def _read_xml(path: Path) -> str:
    path = path.resolve()
    raw = path.read_bytes()  # NOSONAR: local operator-selected; unrestricted by design.
    if raw.startswith(GZIP_MAGIC):
        return gzip.decompress(raw).decode("utf-8")
    return raw.decode("utf-8")


def _book_currency(xml: str) -> tuple[str, str]:
    """The space and id of the first transaction currency found in the book.

    Every transaction carries its own `<trn:currency>`; reusing the first one found is a
    reasonable default for a single-currency book. Falls back to AUD only when the book has
    no transaction yet to read a currency from (research.md: "Follow-up risk, not yet closed"
    for a true multi-currency book, where no single currency is necessarily right).
    """
    match = re.search(
        r"<trn:currency>\s*<cmdty:space>([^<]+)</cmdty:space>\s*<cmdty:id>([^<]+)</cmdty:id>",
        xml,
    )
    if match is None:
        return DEFAULT_CURRENCY
    return match.group(1), match.group(2)


def _transaction_xml(
    row: ImportedTransaction, imbalance_guid: str, currency: tuple[str, str]
) -> str:
    transaction_guid = _guid()
    split_guid = _guid()
    imbalance_split_guid = _guid()
    date_text = row.date.isoformat()
    bank_amount = _fraction(row.amount)
    imbalance_amount = _fraction(-row.amount)
    currency_space, currency_id = currency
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
        f"  <trn:description>{_xml_escape(row.narrative)}</trn:description>\n"
        "  <trn:splits>\n"
        "    <trn:split>\n"
        f'      <split:id type="guid">{split_guid}</split:id>\n'
        f"      <split:reconcile-state>n</split:reconcile-state>\n"
        f"      <split:value>{bank_amount}</split:value>\n"
        f"      <split:quantity>{bank_amount}</split:quantity>\n"
        f'      <split:account type="guid">{row.account.guid}</split:account>\n'
        f"{online_slot}"
        "    </trn:split>\n"
        "    <trn:split>\n"
        f'      <split:id type="guid">{imbalance_split_guid}</split:id>\n'
        "      <split:reconcile-state>n</split:reconcile-state>\n"
        f"      <split:value>{imbalance_amount}</split:value>\n"
        f"      <split:quantity>{imbalance_amount}</split:quantity>\n"
        f'      <split:account type="guid">{imbalance_guid}</split:account>\n'
        "    </trn:split>\n"
        "  </trn:splits>\n"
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


def apply_import(path: Path, rows: tuple[ImportedTransaction, ...]) -> tuple[Path, bytes]:
    """Back up and atomically write new transactions to a plain or gzip GnuCash book."""
    path = path.resolve()
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before --apply")
    if not rows:
        return path, path.read_bytes()  # NOSONAR: local operator-selected; unrestricted by design.
    imbalance_guid = find_imbalance_guid(path)
    raw = path.read_bytes()  # NOSONAR: local operator-selected; unrestricted by design.
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    currency = _book_currency(xml)
    insertion = "".join(_transaction_xml(row, imbalance_guid, currency) for row in rows)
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
        xml = xml[: count.start(1)] + str(old + len(rows)) + xml[count.end(1) :]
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
    raw = path.read_bytes()  # NOSONAR: local operator-selected; unrestricted by design.
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    for split_id in matched_split_ids:
        pattern = (
            rf'(<trn:split>\s*<split:id type="guid">{re.escape(split_id)}</split:id>.*?)'
            r"<split:reconcile-state>[^<]*</split:reconcile-state>"
            r"(.*?)"
            r"</trn:split>"
        )
        xml = re.sub(
            pattern,
            lambda match: (
                match.group(1)
                + "<split:reconcile-state>y</split:reconcile-state>"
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
    new_rows: tuple[ImportedTransaction, ...],
    accepted_possible_duplicates: tuple[ImportedTransaction, ...] = (),
) -> ImportBatch:
    """Write `new_rows` and the accepted possible duplicates, and record the batch's traceability.

    `ImportBatch.transactions` and `.backup_path` stay empty/None when there was nothing to
    write.
    """
    rows = new_rows + accepted_possible_duplicates
    backup, _data = apply_import(path, rows)
    return ImportBatch(
        exports=exports,
        new_rows=new_rows,
        accepted_possible_duplicates=accepted_possible_duplicates,
        transactions=rows,
        backup_path=backup if rows else None,
    )
