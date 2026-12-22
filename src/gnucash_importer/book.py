"""Read the accounts of a GnuCash XML book, read-only.

Only the account section is read, with a streaming parser that stops at the first
transaction. gnewcash is not used here: version 1.4.0 mistakes the `<lot:id>` inside accounts
that hold lots for the account's own id (see specs/001-bank-csv-parser/research.md, R1).
"""

import gzip
import re
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import BinaryIO
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

from gnucash_importer.errors import BookError, Problem
from gnucash_importer.models import (
    DEFAULT_CURRENCY,
    BookAccount,
    ExistingSplit,
    ExistingTransaction,
)

GZIP_MAGIC = b"\x1f\x8b"

# python:S5332 false positive: these are GnuCash's own XML namespace URIs, fixed by the
# file format, not a network endpoint this code calls. GnuCash itself writes `http:`
# namespaces, so switching to `https:` would stop this parser matching real GnuCash books.
_GNC = "{http://www.gnucash.org/XML/gnc}"  # NOSONAR python:S5332
_NAMESPACES = {
    "act": "http://www.gnucash.org/XML/act",  # NOSONAR python:S5332
    "slot": "http://www.gnucash.org/XML/slot",  # NOSONAR python:S5332
    "trn": "http://www.gnucash.org/XML/trn",  # NOSONAR python:S5332
    "ts": "http://www.gnucash.org/XML/ts",  # NOSONAR python:S5332
    "split": "http://www.gnucash.org/XML/split",  # NOSONAR python:S5332
    "cmdty": "http://www.gnucash.org/XML/cmdty",  # NOSONAR python:S5332
}
_ROOT_TAG = "gnc-v2"
_ACCOUNT_TAG = f"{_GNC}account"
# GnuCash writes accounts before transactions and scheduled-transaction templates; the
# templates hold accounts of their own, which are not part of the chart of accounts.
_STOP_TAGS = frozenset({f"{_GNC}transaction", f"{_GNC}template-transactions"})
_ROOT_TYPE = "ROOT"
_PLACEHOLDER_KEY = "placeholder"
_ONLINE_ID_KEY = "online_id"
_IMPORT_MAP_KEY = "import-map"
_CSV_MAP_KEY = "csv-account-map"
_BAYES_MAP_KEY = "import-map-bayes"
_BAYES_FLAT_PREFIX = f"{_BAYES_MAP_KEY}/"
_GUID_RE = re.compile(r"^[0-9a-f]{32}$")
_TRUE = "true"
_SLOT_KEY = "slot:key"
_SLOT_VALUE = "slot:value"


@dataclass(frozen=True, slots=True)
class BookAccounts:
    """The book's accounts (without the root) and GnuCash's CSV account map."""

    by_guid: Mapping[str, BookAccount]
    csv_account_map: Mapping[str, str]  # CSV account value -> account GUID (research R2)
    _by_name: Mapping[str, BookAccount] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        by_name = {account.full_name: account for account in self.by_guid.values()}
        object.__setattr__(self, "_by_name", by_name)

    def by_full_name(self, name: str) -> BookAccount | None:
        """Return the account with this colon-joined full name, if any."""
        return self._by_name.get(name)

    def codes(self) -> tuple[BookAccount, ...]:
        """Return every account that has an account code."""
        return tuple(account for account in self.by_guid.values() if account.code)


@dataclass(frozen=True, slots=True)
class _RawAccount:
    guid: str
    name: str
    account_type: str
    code: str | None
    parent: str | None
    placeholder: bool
    online_id: str | None
    csv_map: tuple[tuple[str, str], ...]
    commodity: tuple[str, str]
    bayes: Mapping[str, Mapping[str, int]]  # token -> target account guid -> count


def load_book_accounts(path: Path) -> BookAccounts:
    """Read the accounts and CSV account map of the plain or gzip XML book at `path`.

    The book is opened read-only. Raises BookError naming the file when it is not a GnuCash
    XML book. A path that cannot be opened is the caller's usage error (OSError propagates).
    """
    raw = _load_raw_accounts(path)
    return BookAccounts(by_guid=_book_accounts(raw), csv_account_map=_csv_map(raw, path))


def load_bayes_data(path: Path) -> dict[str, Mapping[str, Mapping[str, int]]]:
    """Each bank account's own GnuCash Bayesian import-map-bayes data (issue #5).

    GnuCash's own CSV/OFX/QIF importers store this as they go: every word of a manually
    categorised transaction's description, counted against the account it was finally
    posted to. Read-only, and read from the same account slots `load_book_accounts` reads;
    returns account guid -> token -> target account guid -> count, raw and uncleaned.
    """
    raw = _load_raw_accounts(path)
    return {guid: account.bayes for guid, account in raw.items() if account.bayes}


def _load_raw_accounts(path: Path) -> dict[str, _RawAccount]:
    """Read every account in the plain or gzip XML book at `path`, read-only.

    `path` is resolved first: this is a local, single-user CLI (no API, no database, no web
    UI — see AGENTS.md), so `path` is a file the invoking user already has permission to
    read; resolving it only normalises `.`/`..`/symlinks before use, it does not change what
    the user could already access on their own filesystem.
    """
    path = path.resolve()
    try:
        with path.open("rb") as handle:
            compressed = handle.read(len(GZIP_MAGIC)) == GZIP_MAGIC
            handle.seek(0)
            if compressed:
                with gzip.GzipFile(fileobj=handle, mode="rb") as unzipped:
                    return _read_accounts(unzipped, path)
            return _read_accounts(handle, path)
    except (ParseError, DefusedXmlException, EOFError, gzip.BadGzipFile, zlib.error) as exc:
        raise _book_error(path, f"not a GnuCash XML book ({exc.__class__.__name__})") from exc


def load_existing_transactions(path: Path) -> tuple[ExistingTransaction, ...]:
    """Read existing transactions and splits from a GnuCash XML book."""
    try:
        with path.open("rb") as handle:  # NOSONAR pythonsecurity:S8707
            compressed = handle.read(len(GZIP_MAGIC)) == GZIP_MAGIC
            handle.seek(0)
            if compressed:
                with gzip.GzipFile(fileobj=handle, mode="rb") as unzipped:
                    return _read_transactions(unzipped)
            return _read_transactions(handle)
    except (ParseError, DefusedXmlException, EOFError, gzip.BadGzipFile, zlib.error) as exc:
        raise _book_error(path, f"not a GnuCash XML book ({exc.__class__.__name__})") from exc


def _read_transactions(stream: BinaryIO | gzip.GzipFile) -> tuple[ExistingTransaction, ...]:
    """Read every real transaction, stopping before scheduled-transaction templates.

    A template transaction nested inside `<gnc:template-transactions>` is itself a
    `<gnc:transaction>` element, so its own "end" event fires before the surrounding
    `<gnc:template-transactions>` element's "end" event does. Breaking there would already
    be too late; this breaks on the template section's *start* instead, the same stop point
    `_read_accounts` uses for its own accounts.
    """
    transactions: list[ExistingTransaction] = []
    for event, element in iterparse(stream, events=("start", "end")):
        if event == "start":
            if element.tag == f"{_GNC}template-transactions":
                break
            continue
        if element.tag == f"{_GNC}transaction":
            transaction = _parse_transaction(element)
            if transaction is not None:
                transactions.append(transaction)
            element.clear()
    return tuple(transactions)


def _parse_transaction(element: Element) -> ExistingTransaction | None:
    guid = element.findtext("trn:id", default="", namespaces=_NAMESPACES).strip()
    date_text = element.findtext(
        "trn:date-posted/ts:date", default="", namespaces=_NAMESPACES
    ).strip()
    if not guid or len(date_text) < 10:
        return None
    transaction_date = date.fromisoformat(date_text[:10])
    description = element.findtext("trn:description", default="", namespaces=_NAMESPACES).strip()
    splits: list[ExistingSplit] = []
    for split in element.findall("trn:splits/trn:split", _NAMESPACES):
        parsed = _parse_split(split)
        if parsed is not None:
            splits.append(parsed)
    return ExistingTransaction(
        guid=guid,
        date=transaction_date,
        description=description,
        splits=tuple(splits),
    )


def _parse_split(element: Element) -> ExistingSplit | None:
    guid = element.findtext("split:id", default="", namespaces=_NAMESPACES).strip()
    account_guid = element.findtext("split:account", default="", namespaces=_NAMESPACES).strip()
    value = element.findtext("split:value", default="", namespaces=_NAMESPACES).strip()
    if not guid or not account_guid or not value:
        return None
    state = (
        element.findtext("split:reconciled-state", default="n", namespaces=_NAMESPACES).strip()
        or "n"
    )
    reconciled_text = element.findtext(
        "split:reconcile-date/ts:date", default="", namespaces=_NAMESPACES
    ).strip()
    reconciled_date = (
        date.fromisoformat(reconciled_text[:10]) if len(reconciled_text) >= 10 else None
    )
    return ExistingSplit(
        guid=guid,
        account_guid=account_guid,
        amount=_fraction(value),
        reconciled_state=state,
        reconciled_date=reconciled_date,
        online_id=_split_online_id(element),
    )


def _split_online_id(element: Element) -> str | None:
    for slot in element.findall("split:slots/slot", _NAMESPACES):
        key = slot.findtext("slot:key", default="", namespaces=_NAMESPACES).strip()
        if key == _ONLINE_ID_KEY:
            value = slot.findtext("slot:value", default="", namespaces=_NAMESPACES).strip()
            return value or None
    return None


def _fraction(value: str) -> Decimal:
    numerator, _, denominator = value.partition("/")
    if denominator:
        return Decimal(numerator) / Decimal(denominator)
    return Decimal(numerator)


def _read_accounts(stream: BinaryIO | gzip.GzipFile, path: Path) -> dict[str, _RawAccount]:
    accounts: dict[str, _RawAccount] = {}
    root_checked = False
    for event, element in iterparse(stream, events=("start", "end")):
        if event == "start":
            if not root_checked:
                if element.tag != _ROOT_TAG:
                    raise _book_error(path, "not a GnuCash XML book (unexpected root element)")
                root_checked = True
            elif element.tag in _STOP_TAGS:
                break
        elif element.tag == _ACCOUNT_TAG:
            account = _parse_account(element)
            accounts[account.guid] = account
            element.clear()
    return accounts


def _parse_account(element: Element) -> _RawAccount:
    placeholder = False
    online_id: str | None = None
    csv_map: list[tuple[str, str]] = []
    bayes: dict[str, dict[str, int]] = {}
    for slot in element.iterfind("act:slots/slot", _NAMESPACES):
        key = slot.findtext(_SLOT_KEY, default="", namespaces=_NAMESPACES)
        if key == _PLACEHOLDER_KEY:
            value = slot.findtext(_SLOT_VALUE, default="", namespaces=_NAMESPACES)
            placeholder = value.strip().lower() == _TRUE
        elif key == _ONLINE_ID_KEY:
            value = slot.findtext(_SLOT_VALUE, default="", namespaces=_NAMESPACES).strip()
            online_id = value or None
        elif key == _IMPORT_MAP_KEY:
            csv_map.extend(_csv_map_entries(slot))
            bayes.update(_bayes_entries(slot))
        elif key.startswith(_BAYES_FLAT_PREFIX):
            _merge_flat_bayes_entry(bayes, key, slot)
    return _RawAccount(
        guid=_text(element, "act:id"),
        name=_text(element, "act:name"),
        account_type=_text(element, "act:type"),
        code=element.findtext("act:code", namespaces=_NAMESPACES) or None,
        parent=element.findtext("act:parent", namespaces=_NAMESPACES),
        placeholder=placeholder,
        online_id=online_id,
        csv_map=tuple(csv_map),
        commodity=_account_commodity(element),
        bayes=bayes,
    )


def _account_commodity(element: Element) -> tuple[str, str]:
    """The account's own `<act:commodity>` space/id, or `DEFAULT_CURRENCY` when absent."""
    commodity = element.find("act:commodity", _NAMESPACES)
    if commodity is None:
        return DEFAULT_CURRENCY
    space = commodity.findtext("cmdty:space", default="", namespaces=_NAMESPACES).strip()
    commodity_id = commodity.findtext("cmdty:id", default="", namespaces=_NAMESPACES).strip()
    return (space, commodity_id) if space and commodity_id else DEFAULT_CURRENCY


def _csv_map_entries(import_map: Element) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for frame in import_map.iterfind(f"{_SLOT_VALUE}/slot", _NAMESPACES):
        if frame.findtext(_SLOT_KEY, namespaces=_NAMESPACES) != _CSV_MAP_KEY:
            continue
        for entry in frame.iterfind(f"{_SLOT_VALUE}/slot", _NAMESPACES):
            key = entry.findtext(_SLOT_KEY, default="", namespaces=_NAMESPACES)
            guid = entry.findtext(_SLOT_VALUE, default="", namespaces=_NAMESPACES).strip()
            entries.append((key, guid))
    return entries


def _bayes_entries(import_map: Element) -> dict[str, dict[str, int]]:
    """GnuCash's own learned token -> target account guid -> count, for one account.

    Mirrors `_csv_map_entries`'s traversal of the same `import-map` frame, one level
    deeper: each token is itself a frame whose entries are keyed by target account guid.
    """
    tokens: dict[str, dict[str, int]] = {}
    for frame in import_map.iterfind(f"{_SLOT_VALUE}/slot", _NAMESPACES):
        if frame.findtext(_SLOT_KEY, namespaces=_NAMESPACES) != _BAYES_MAP_KEY:
            continue
        for token_slot in frame.iterfind(f"{_SLOT_VALUE}/slot", _NAMESPACES):
            token = token_slot.findtext(_SLOT_KEY, default="", namespaces=_NAMESPACES)
            counts: dict[str, int] = {}
            for account_slot in token_slot.iterfind(f"{_SLOT_VALUE}/slot", _NAMESPACES):
                guid = account_slot.findtext(_SLOT_KEY, default="", namespaces=_NAMESPACES).strip()
                count_text = account_slot.findtext(
                    _SLOT_VALUE, default="", namespaces=_NAMESPACES
                ).strip()
                if guid and count_text.lstrip("-").isdigit():
                    counts[guid] = int(count_text)
            if token and counts:
                tokens[token] = counts
    return tokens


def _merge_flat_bayes_entry(bayes: dict[str, dict[str, int]], key: str, slot: Element) -> None:
    """Parse one flat-KVP bayes slot and merge it into `bayes`.

    Newer GnuCash books (the "Account GUID based bayesian with flat KVP" feature) store
    `import-map-bayes` as flat sibling slots under `<act:slots>` instead of nested frames:
    `import-map-bayes/<token>/<target account guid>` -> `<count>`. The token comes first and
    may itself contain `/`, so only the final `/`-separated segment (the guid) is split off.
    """
    remainder = key[len(_BAYES_FLAT_PREFIX) :]
    token, separator, guid = remainder.rpartition("/")
    if not separator or not token or not _GUID_RE.match(guid):
        return
    count_text = slot.findtext(_SLOT_VALUE, default="", namespaces=_NAMESPACES).strip()
    if not count_text.lstrip("-").isdigit():
        return
    bayes.setdefault(token, {})[guid] = int(count_text)


def _text(element: Element, tag: str) -> str:
    return (element.findtext(tag, default="", namespaces=_NAMESPACES)).strip()


def _book_accounts(raw: Mapping[str, _RawAccount]) -> dict[str, BookAccount]:
    accounts: dict[str, BookAccount] = {}
    for account in raw.values():
        if account.account_type == _ROOT_TYPE:
            continue
        accounts[account.guid] = BookAccount(
            guid=account.guid,
            full_name=_full_name(account, raw),
            account_type=account.account_type,
            code=account.code,
            placeholder=account.placeholder,
            online_id=account.online_id,
            commodity=account.commodity,
        )
    return accounts


def _full_name(account: _RawAccount, raw: Mapping[str, _RawAccount]) -> str:
    names = [account.name]
    seen = {account.guid}
    parent = raw.get(account.parent or "")
    while parent is not None and parent.account_type != _ROOT_TYPE and parent.guid not in seen:
        names.append(parent.name)
        seen.add(parent.guid)
        parent = raw.get(parent.parent or "")
    return ":".join(reversed(names))


def _csv_map(raw: Mapping[str, _RawAccount], path: Path) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for account in raw.values():
        for key, guid in account.csv_map:
            if mapping.setdefault(key, guid) != guid:
                names = sorted(
                    _full_name(raw[target], raw) if target in raw else "a deleted account"
                    for target in (mapping[key], guid)
                )
                raise _book_error(
                    path,
                    f"a csv-account-map entry is mapped to two accounts: {', '.join(names)}; "
                    "fix it in GnuCash's CSV import account map",
                )
    return mapping


def _book_error(path: Path, message: str) -> BookError:
    return BookError([Problem(message, file=path)])
