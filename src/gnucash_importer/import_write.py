"""Safe GnuCash XML import and reconciled-state updates."""

import gzip
import os
import re
import shutil
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

from gnucash_importer.errors import UsageError
from gnucash_importer.models import ImportedTransaction

GZIP_MAGIC = b"\x1f\x8b"


def _guid() -> str:
    return uuid.uuid4().hex


def _fraction(value: Decimal) -> str:
    denominator = 100
    scaled = value * denominator
    numerator = int(scaled)
    if Decimal(numerator) != scaled:
        denominator = 1000000
        numerator = int(value * denominator)
    return f"{numerator}/{denominator}"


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
    temp: Path | None = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", delete=False) as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            temp = Path(handle.name)
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def find_imbalance_guid(path: Path) -> str:
    """Find an existing Imbalance account GUID; create a placeholder value is not supported."""
    data = _read_xml(path)
    match = re.search(
        r"<gnc:account[^>]*>.*?<act:name>Imbalance[^<]*</act:name>.*?<act:id[^>]*>([^<]+)</act:id>",
        data,
        re.DOTALL,
    )
    if match is None:
        raise UsageError("no GnuCash Imbalance account found; create an Imbalance account first")
    return match.group(1).strip()


def _read_xml(path: Path) -> str:
    raw = path.read_bytes()
    if raw.startswith(GZIP_MAGIC):
        return gzip.decompress(raw).decode("utf-8")
    return raw.decode("utf-8")


def _transaction_xml(row: ImportedTransaction, imbalance_guid: str) -> str:
    transaction_guid = _guid()
    split_guid = _guid()
    imbalance_split_guid = _guid()
    date_text = row.date.isoformat()
    bank_amount = _fraction(row.amount)
    imbalance_amount = _fraction(-row.amount)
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
        "    <cmdty:space>CURRENCY</cmdty:space>\n"
        "    <cmdty:id>AUD</cmdty:id>\n"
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
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before --apply")
    if not rows:
        return path, path.read_bytes()
    imbalance_guid = find_imbalance_guid(path)
    raw = path.read_bytes()
    compressed = raw.startswith(GZIP_MAGIC)
    xml = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")
    insertion = "".join(_transaction_xml(row, imbalance_guid) for row in rows)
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
    if is_gnucash_locked(path):
        raise UsageError("GnuCash has the book open or locked; close it before reconcile")
    raw = path.read_bytes()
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
