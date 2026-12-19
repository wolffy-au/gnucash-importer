"""Read the accounts of a GnuCash XML book, read-only.

Only the account section is read, with a streaming parser that stops at the first
transaction. gnewcash is not used here: version 1.4.0 mistakes the `<lot:id>` inside accounts
that hold lots for the account's own id (see specs/001-bank-csv-parser/research.md, R1).
"""

import gzip
import zlib
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO
from xml.etree.ElementTree import Element, ParseError

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import iterparse

from gnucash_importer.errors import BookError, Problem
from gnucash_importer.models import BookAccount

GZIP_MAGIC = b"\x1f\x8b"

# python:S5332 false positive: these are GnuCash's own XML namespace URIs, fixed by the
# file format, not a network endpoint this code calls. GnuCash itself writes `http:`
# namespaces, so switching to `https:` would stop this parser matching real GnuCash books.
_GNC = "{http://www.gnucash.org/XML/gnc}"  # NOSONAR python:S5332
_NAMESPACES = {
    "act": "http://www.gnucash.org/XML/act",  # NOSONAR python:S5332
    "slot": "http://www.gnucash.org/XML/slot",  # NOSONAR python:S5332
}
_ROOT_TAG = "gnc-v2"
_ACCOUNT_TAG = f"{_GNC}account"
# GnuCash writes accounts before transactions and scheduled-transaction templates; the
# templates hold accounts of their own, which are not part of the chart of accounts.
_STOP_TAGS = frozenset({f"{_GNC}transaction", f"{_GNC}template-transactions"})
_ROOT_TYPE = "ROOT"
_PLACEHOLDER_KEY = "placeholder"
_IMPORT_MAP_KEY = "import-map"
_CSV_MAP_KEY = "csv-account-map"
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
    csv_map: tuple[tuple[str, str], ...]


def load_book_accounts(path: Path) -> BookAccounts:
    """Read the accounts and CSV account map of the plain or gzip XML book at `path`.

    The book is opened read-only. Raises BookError naming the file when it is not a GnuCash
    XML book. A path that cannot be opened is the caller's usage error (OSError propagates).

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
                    raw = _read_accounts(unzipped, path)
            else:
                raw = _read_accounts(handle, path)
    except (ParseError, DefusedXmlException, EOFError, gzip.BadGzipFile, zlib.error) as exc:
        raise _book_error(path, f"not a GnuCash XML book ({exc.__class__.__name__})") from exc
    return BookAccounts(by_guid=_book_accounts(raw), csv_account_map=_csv_map(raw, path))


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
    csv_map: list[tuple[str, str]] = []
    for slot in element.iterfind("act:slots/slot", _NAMESPACES):
        key = slot.findtext(_SLOT_KEY, default="", namespaces=_NAMESPACES)
        if key == _PLACEHOLDER_KEY:
            value = slot.findtext(_SLOT_VALUE, default="", namespaces=_NAMESPACES)
            placeholder = value.strip().lower() == _TRUE
        elif key == _IMPORT_MAP_KEY:
            csv_map.extend(_csv_map_entries(slot))
    return _RawAccount(
        guid=_text(element, "act:id"),
        name=_text(element, "act:name"),
        account_type=_text(element, "act:type"),
        code=element.findtext("act:code", namespaces=_NAMESPACES) or None,
        parent=element.findtext("act:parent", namespaces=_NAMESPACES),
        placeholder=placeholder,
        csv_map=tuple(csv_map),
    )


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
