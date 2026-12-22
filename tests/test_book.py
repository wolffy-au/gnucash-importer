import gzip
import hashlib
from decimal import Decimal
from pathlib import Path
from xml.etree.ElementTree import Element, SubElement

import pytest

from fixtures import parser_book as pb
from gnucash_importer.book import (
    BookAccounts,
    _fraction,
    _parse_split,
    _parse_transaction,
    load_bayes_data,
    load_book_accounts,
    load_existing_transactions,
)
from gnucash_importer.errors import BookError


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_gzip_and_plain_books_give_the_same_accounts(
    book_path: Path, plain_book_path: Path
) -> None:
    assert load_book_accounts(book_path) == load_book_accounts(plain_book_path)


def test_full_names_exclude_the_root(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    names = {account.full_name for account in accounts.by_guid.values()}
    assert "Assets:Bank:Everyday" in names
    assert "Liabilities:Home Loan" in names
    assert not any(name.startswith("Root Account") for name in names)
    assert pb.ROOT_GUID not in accounts.by_guid


def test_code_type_and_placeholder_are_read(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    everyday = accounts.by_guid[pb.EVERYDAY_GUID]
    assert everyday.code == "000-111 222333"
    assert everyday.account_type == "BANK"
    assert everyday.placeholder is False
    bank = accounts.by_guid[pb.BANK_GUID]
    assert bank.placeholder is True
    assert bank.code == "000-555 666-777"
    assert accounts.by_guid[pb.HOME_LOAN_GUID].code is None


def test_account_level_online_id_is_read(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    assert accounts.by_guid[pb.HOME_LOAN_GUID].online_id == pb.HOME_LOAN_ONLINE_ID
    assert accounts.by_guid[pb.EVERYDAY_GUID].online_id is None


def test_each_account_s_own_commodity_is_read(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    assert accounts.by_guid[pb.EVERYDAY_GUID].commodity == ("CURRENCY", "AUD")


def test_bayes_data_is_read_per_account_and_token(book_path: Path) -> None:
    bayes = load_bayes_data(book_path)
    assert bayes[pb.EVERYDAY_GUID]["COFFEE"] == {pb.SPARE_GUID: 5}
    assert bayes[pb.EVERYDAY_GUID]["SHARED"] == {pb.SPARE_GUID: 4, pb.BILLS_GUID: 4}
    assert pb.BILLS_GUID not in bayes  # an account with no import-map-bayes slot at all


def test_bayes_data_in_flat_kvp_form_is_also_read(tmp_path: Path) -> None:
    # Newer GnuCash books ("Account GUID based bayesian with flat KVP") store
    # import-map-bayes as flat sibling slots, not nested frames: a token may itself
    # contain "/", so only the final "/"-separated segment (the target guid) is split off.
    flat_guid = "00000000000000000000000000000fla"
    slots = (
        "  <act:slots>\n"
        "    <slot>\n"
        f"      <slot:key>import-map-bayes/A/B/{pb.SPARE_GUID}</slot:key>\n"
        '      <slot:value type="integer">3</slot:value>\n'
        "    </slot>\n"
        "    <slot>\n"
        f"      <slot:key>import-map-bayes/COFFEE/{pb.SPARE_GUID}</slot:key>\n"
        '      <slot:value type="integer">7</slot:value>\n'
        "    </slot>\n"
        "    <slot>\n"
        "      <slot:key>import-map-bayes/NOSLASH</slot:key>\n"
        '      <slot:value type="integer">1</slot:value>\n'
        "    </slot>\n"
        "    <slot>\n"
        f"      <slot:key>import-map-bayes/BADCOUNT/{pb.SPARE_GUID}</slot:key>\n"
        '      <slot:value type="string">not-a-number</slot:value>\n'
        "    </slot>\n"
        "    <slot>\n"
        "      <slot:key>import-map-bayes/REF 123/456/not-a-real-guid</slot:key>\n"
        '      <slot:value type="integer">9</slot:value>\n'
        "    </slot>\n"
        "  </act:slots>\n"
    )
    flat_account = (
        '<gnc:account version="2.0.0">\n'
        "  <act:name>Flat Bayes</act:name>\n"
        f'  <act:id type="guid">{flat_guid}</act:id>\n'
        "  <act:type>BANK</act:type>\n"
        f"{slots}"
        f'  <act:parent type="guid">{pb.ROOT_GUID}</act:parent>\n'
        "</gnc:account>\n"
    )
    path = tmp_path / "flat-bayes.gnucash"
    path.write_text(
        pb.book_xml().replace(pb._TRANSACTION, flat_account + pb._TRANSACTION),
        encoding="utf-8",
    )
    bayes = load_bayes_data(path)
    assert bayes[flat_guid]["A/B"] == {pb.SPARE_GUID: 3}
    assert bayes[flat_guid]["COFFEE"] == {pb.SPARE_GUID: 7}
    assert "NOSLASH" not in bayes[flat_guid]  # no "/" separating token from guid
    assert "BADCOUNT" not in bayes[flat_guid]  # non-integer count
    assert "REF 123" not in bayes[flat_guid]  # final segment is not a 32-hex-digit guid


def test_an_account_with_lots_keeps_its_own_guid(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    assert accounts.by_guid[pb.SHARES_GUID].full_name == "Assets:Shares"
    assert pb.LOT_GUID not in accounts.by_guid


def test_csv_account_map_maps_keys_to_guids(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    assert accounts.csv_account_map == {
        pb.HOME_LOAN_NUMBER: pb.HOME_LOAN_GUID,
        pb.STALE_NUMBER: pb.DELETED_GUID,
    }


def test_reading_stops_at_the_first_transaction(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    assert len(accounts.by_guid) == 10  # every account but the root; no template accounts


def test_existing_transactions_match_for_plain_and_gzip_books(
    book_path: Path, plain_book_path: Path
) -> None:
    compressed_transactions = load_existing_transactions(book_path)
    plain_transactions = load_existing_transactions(plain_book_path)

    assert compressed_transactions == plain_transactions
    assert len(compressed_transactions) == 2
    transaction = compressed_transactions[0]
    assert transaction.guid == "000000000000000000000000000000c0"
    assert transaction.description == "Opening balance"
    assert transaction.splits[0].amount == Decimal("100")


def test_reading_stops_at_templates_when_there_are_no_transactions(tmp_path: Path) -> None:
    text = pb.book_xml().replace(pb._TRANSACTION, "")
    path = tmp_path / "no-transactions.gnucash"
    path.write_text(text, encoding="utf-8")
    assert len(load_book_accounts(path).by_guid) == 10


def test_a_book_with_only_accounts_is_read_to_the_end(tmp_path: Path) -> None:
    text = pb.book_xml().replace(pb._TRANSACTION, "").replace(pb._TEMPLATES, "")
    path = tmp_path / "accounts-only.gnucash"
    path.write_text(text, encoding="utf-8")
    assert len(load_book_accounts(path).by_guid) == 10


def test_the_book_file_is_unchanged(book_path: Path) -> None:
    before = _sha256(book_path)
    load_book_accounts(book_path)
    assert _sha256(book_path) == before


def test_by_full_name_and_codes(book_path: Path) -> None:
    accounts = load_book_accounts(book_path)
    everyday = accounts.by_full_name("Assets:Bank:Everyday")
    assert everyday is not None
    assert everyday.guid == pb.EVERYDAY_GUID
    assert accounts.by_full_name("Assets:Nope") is None
    coded = {account.guid for account in accounts.codes()}
    assert coded == {
        pb.BANK_GUID,
        pb.EVERYDAY_GUID,
        pb.BILLS_GUID,
        pb.OLD_SAVINGS_GUID,
        pb.SPARE_GUID,
    }


def test_book_accounts_can_be_built_directly() -> None:
    empty = BookAccounts(by_guid={}, csv_account_map={})
    assert empty.codes() == ()


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not xml at all",
        b"<?xml version='1.0'?><other/>",
        b"SQLite format 3\x00",
        b"\x1f\x8b\x08 truncated gzip",
        gzip.compress(b"<gnc-v2><unclosed>"),
        b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><gnc-v2>&a;</gnc-v2>',
    ],
    ids=["empty", "text", "other-xml", "sqlite", "bad-gzip", "broken-xml", "entities"],
)
def test_a_file_that_is_not_an_xml_book_is_a_book_error(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "bad.gnucash"
    path.write_bytes(content)
    with pytest.raises(BookError) as caught:
        load_book_accounts(path)
    (problem,) = caught.value.problems
    assert problem.file == path


def test_a_csv_map_key_mapped_to_two_accounts_is_a_book_error(tmp_path: Path) -> None:
    text = pb.book_xml().replace(
        "<act:code>444555</act:code>\n",
        "<act:code>444555</act:code>\n"
        + "  <act:slots>\n"
        + pb._csv_map({pb.HOME_LOAN_NUMBER: pb.BILLS_GUID})
        + "  </act:slots>\n",
    )
    path = tmp_path / "conflict.gnucash"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(BookError) as caught:
        load_book_accounts(path)
    assert "csv-account-map" in caught.value.problems[0].message
    assert pb.HOME_LOAN_NUMBER not in str(caught.value)


def test_a_parent_cycle_does_not_loop_forever(tmp_path: Path) -> None:
    loop_guid = "00000000000000000000000000000fff"
    cyclic = pb._account("Loop", loop_guid, "ASSET", loop_guid)
    path = tmp_path / "cycle.gnucash"
    path.write_text(
        pb.book_xml().replace(pb._TRANSACTION, cyclic + pb._TRANSACTION), encoding="utf-8"
    )
    assert load_book_accounts(path).by_guid[loop_guid].full_name == "Loop"


def test_an_account_with_no_commodity_falls_back_to_default_currency(tmp_path: Path) -> None:
    no_commodity_guid = "00000000000000000000000000000ffe"
    no_commodity = (
        '<gnc:account version="2.0.0">\n'
        "  <act:name>No Commodity</act:name>\n"
        f'  <act:id type="guid">{no_commodity_guid}</act:id>\n'
        "  <act:type>ASSET</act:type>\n"
        f'  <act:parent type="guid">{pb.ROOT_GUID}</act:parent>\n'
        "</gnc:account>\n"
    )
    path = tmp_path / "no-commodity.gnucash"
    path.write_text(
        pb.book_xml().replace(pb._TRANSACTION, no_commodity + pb._TRANSACTION), encoding="utf-8"
    )
    assert load_book_accounts(path).by_guid[no_commodity_guid].commodity == ("CURRENCY", "AUD")


def test_fraction_accepts_bare_integer_split_value() -> None:
    assert _fraction("123") == Decimal("123")


@pytest.mark.parametrize(
    "missing",
    ["id", "date"],
)
def test_parse_transaction_returns_none_for_missing_id_or_short_date(missing: str) -> None:
    element = Element("{http://www.gnucash.org/XML/gnc}transaction")
    if missing != "id":
        SubElement(element, "{http://www.gnucash.org/XML/trn}id").text = "transaction-id"
    date_element = SubElement(element, "{http://www.gnucash.org/XML/trn}date-posted")
    SubElement(date_element, "{http://www.gnucash.org/XML/ts}date").text = (
        "2026-11-01" if missing != "date" else "2026"
    )

    assert _parse_transaction(element) is None


@pytest.mark.parametrize("missing", ["id", "account", "value"])
def test_parse_split_returns_none_for_missing_required_field(missing: str) -> None:
    element = Element("{http://www.gnucash.org/XML/trn}split")
    if missing != "id":
        SubElement(element, "{http://www.gnucash.org/XML/split}id").text = "split-id"
    if missing != "account":
        SubElement(element, "{http://www.gnucash.org/XML/split}account").text = "account-id"
    if missing != "value":
        SubElement(element, "{http://www.gnucash.org/XML/split}value").text = "100/100"

    assert _parse_split(element) is None
