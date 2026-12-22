"""Write a small synthetic GnuCash XML book for the parser and import-write tests.

`.gnucash` files are git-ignored, so the tests generate this book into a temporary folder.
All names, codes and account numbers are invented. The book covers what the parser has to
cope with in real books: account codes with separators, a code that omits leading digits,
two codes that both suffix-match one number, GnuCash's CSV account map (including a stale
entry), a placeholder account with a code, and an account holding lots (whose `<lot:id>`
must not be mistaken for the account's id). It also covers what issue #11's write-path proof
needs: a price in the pricedb, and a scheduled transaction with its own template account and
template transaction (002-mvp-import-reconcile, FR-025). A second, already-categorised
transaction (`_BAYES_HISTORY_TRANSACTION`) gives `_BAYES_MAP`'s `COFFEE` a second agreeing
token, `GROCER`, with the recent corroborating register entry the Bayesian classifier's
cleanup step requires (006-bayes-token-classifier T039).

"""

import gzip as gzip_module
from pathlib import Path

ROOT_GUID = "00000000000000000000000000000001"
ASSETS_GUID = "00000000000000000000000000000002"
BANK_GUID = "00000000000000000000000000000003"
EVERYDAY_GUID = "00000000000000000000000000000004"
BILLS_GUID = "00000000000000000000000000000005"
OLD_SAVINGS_GUID = "00000000000000000000000000000006"
SPARE_GUID = "00000000000000000000000000000007"
LIABILITIES_GUID = "00000000000000000000000000000008"
HOME_LOAN_GUID = "00000000000000000000000000000009"
SHARES_GUID = "0000000000000000000000000000000a"
LOT_GUID = "0000000000000000000000000000000b"
DELETED_GUID = "0000000000000000000000000000dead"
IMBALANCE_GUID = "0000000000000000000000000000000c"
TEMPLATE_ROOT_GUID = "000000000000000000000000000000d0"
TEMPLATE_ACCOUNT_GUID = "000000000000000000000000000000d1"
TEMPLATE_TRANSACTION_GUID = "000000000000000000000000000000d2"
TEMPLATE_SPLIT_GUID = "000000000000000000000000000000d3"
SCHEDXACTION_GUID = "000000000000000000000000000000d4"
PRICE_GUID = "000000000000000000000000000000d5"

# Export account numbers (invented) and how each resolves against this book.
EVERYDAY_NUMBER = "000111222333"  # digits equal Everyday's code "000-111 222333"
BILLS_NUMBER = "000333444555"  # Bills' code "444555" is its only digit suffix
AMBIGUOUS_NUMBER = "000888887777"  # suffix of both "7777" and "87777"
HOME_LOAN_NUMBER = "000999000111"  # CSV account map key for Home Loan
STALE_NUMBER = "000666000666"  # CSV account map key whose account was deleted
PLACEHOLDER_NUMBER = "000555666777"  # code of the placeholder account Assets:Bank
UNMAPPED_NUMBER = "000222000888"  # in neither the map nor any code
HOME_LOAN_ONLINE_ID = "AqB-000999000111"  # Home Loan's own account-level online_id

_HEADER = """<?xml version="1.0" encoding="utf-8" ?>
<gnc-v2
     xmlns:gnc="http://www.gnucash.org/XML/gnc"
     xmlns:act="http://www.gnucash.org/XML/act"
     xmlns:book="http://www.gnucash.org/XML/book"
     xmlns:cd="http://www.gnucash.org/XML/cd"
     xmlns:cmdty="http://www.gnucash.org/XML/cmdty"
     xmlns:price="http://www.gnucash.org/XML/price"
     xmlns:slot="http://www.gnucash.org/XML/slot"
     xmlns:split="http://www.gnucash.org/XML/split"
     xmlns:sx="http://www.gnucash.org/XML/sx"
     xmlns:recurrence="http://www.gnucash.org/XML/recurrence"
     xmlns:trn="http://www.gnucash.org/XML/trn"
     xmlns:ts="http://www.gnucash.org/XML/ts"
     xmlns:lot="http://www.gnucash.org/XML/lot">
<gnc:count-data cd:type="book">1</gnc:count-data>
<gnc:book version="2.0.0">
<book:id type="guid">000000000000000000000000000000b0</book:id>
<gnc:count-data cd:type="commodity">1</gnc:count-data>
<gnc:count-data cd:type="account">11</gnc:count-data>
<gnc:count-data cd:type="transaction">2</gnc:count-data>
<gnc:count-data cd:type="schedxaction">1</gnc:count-data>
<gnc:commodity version="2.0.0">
  <cmdty:space>CURRENCY</cmdty:space>
  <cmdty:id>AUD</cmdty:id>
</gnc:commodity>
"""

# One exchange-rate price, as GnuCash's pricedb holds for every currency pair it has
# ever quoted. The round trip must leave it untouched.
_PRICEDB = f"""<gnc:pricedb version="1">
  <price>
    <price:id type="guid">{PRICE_GUID}</price:id>
    <price:commodity>
      <cmdty:space>CURRENCY</cmdty:space>
      <cmdty:id>AUD</cmdty:id>
    </price:commodity>
    <price:currency>
      <cmdty:space>CURRENCY</cmdty:space>
      <cmdty:id>USD</cmdty:id>
    </price:currency>
    <price:time>
      <ts:date>2026-11-01 00:00:00 +0000</ts:date>
    </price:time>
    <price:source>user:price-editor</price:source>
    <price:type>last</price:type>
    <price:value>65/100</price:value>
  </price>
</gnc:pricedb>
"""

BAYES_HISTORY_TRANSACTION_GUID = "000000000000000000000000000000c3"

# A second, already-correctly-categorised transaction so the shared fixture's `_BAYES_MAP`
# has a second token (`GROCER`, alongside `COFFEE`) that `bayes_cleanup.clean()` recognises as
# recently seen (006-bayes-token-classifier T039, quickstart.md Scenario 1). Posted between
# Old Savings and Spare, neither a reconciled CSV-mapped account nor "Opening balance"'s own
# Everyday/Imbalance pair, so it adds no book-balance change any existing test depends on.
_BAYES_HISTORY_TRANSACTION = f"""<gnc:transaction version="2.0.0">
  <trn:id type="guid">{BAYES_HISTORY_TRANSACTION_GUID}</trn:id>
  <trn:currency>
    <cmdty:space>CURRENCY</cmdty:space>
    <cmdty:id>AUD</cmdty:id>
  </trn:currency>
  <trn:date-posted>
    <ts:date>2026-11-02 10:59:00 +0000</ts:date>
  </trn:date-posted>
  <trn:date-entered>
    <ts:date>2026-11-02 10:59:00 +0000</ts:date>
  </trn:date-entered>
  <trn:description>COFFEE GROCER run</trn:description>
  <trn:splits>
    <trn:split>
      <split:id type="guid">000000000000000000000000000000c4</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>-500/100</split:value>
      <split:quantity>-500/100</split:quantity>
      <split:account type="guid">{OLD_SAVINGS_GUID}</split:account>
    </trn:split>
    <trn:split>
      <split:id type="guid">000000000000000000000000000000c5</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>500/100</split:value>
      <split:quantity>500/100</split:quantity>
      <split:account type="guid">{SPARE_GUID}</split:account>
    </trn:split>
  </trn:splits>
</gnc:transaction>
"""

_TRANSACTION = f"""<gnc:transaction version="2.0.0">
  <trn:id type="guid">000000000000000000000000000000c0</trn:id>
  <trn:currency>
    <cmdty:space>CURRENCY</cmdty:space>
    <cmdty:id>AUD</cmdty:id>
  </trn:currency>
  <trn:date-posted>
    <ts:date>2026-11-01 10:59:00 +0000</ts:date>
  </trn:date-posted>
  <trn:date-entered>
    <ts:date>2026-11-01 10:59:00 +0000</ts:date>
  </trn:date-entered>
  <trn:description>Opening balance</trn:description>
  <trn:splits>
    <trn:split>
      <split:id type="guid">000000000000000000000000000000c1</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>10000/100</split:value>
      <split:quantity>10000/100</split:quantity>
      <split:account type="guid">{EVERYDAY_GUID}</split:account>
    </trn:split>
    <trn:split>
      <split:id type="guid">000000000000000000000000000000c2</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>-10000/100</split:value>
      <split:quantity>-10000/100</split:quantity>
      <split:account type="guid">{IMBALANCE_GUID}</split:account>
    </trn:split>
  </trn:splits>
</gnc:transaction>
"""

# A scheduled transaction referencing a template account/transaction, as real GnuCash books
# hold them: after `_TEMPLATES`, since GnuCash resolves `sx:templ-acct` against the template
# account immediately, not deferred, so the template must already be loaded. It is past the
# reader's stop tag (`<gnc:template-transactions>`), so `_read_transactions` never sees it;
# the round trip must still leave it byte-for-byte unchanged.
_SCHEDXACTIONS = f"""<gnc:schedxaction version="2.0.0">
  <sx:id type="guid">{SCHEDXACTION_GUID}</sx:id>
  <sx:name>Rent</sx:name>
  <sx:enabled>y</sx:enabled>
  <sx:autoCreate>n</sx:autoCreate>
  <sx:autoCreateNotify>n</sx:autoCreateNotify>
  <sx:advanceCreateDays>0</sx:advanceCreateDays>
  <sx:advanceRemindDays>0</sx:advanceRemindDays>
  <sx:instanceCount>0</sx:instanceCount>
  <sx:start>
    <gdate>2026-11-01</gdate>
  </sx:start>
  <sx:templ-acct type="guid">{TEMPLATE_ACCOUNT_GUID}</sx:templ-acct>
  <sx:schedule>
    <gnc:recurrence version="1.0.0">
      <recurrence:mult>1</recurrence:mult>
      <recurrence:period_type>month</recurrence:period_type>
      <recurrence:start>
        <gdate>2026-11-01</gdate>
      </recurrence:start>
    </gnc:recurrence>
  </sx:schedule>
</gnc:schedxaction>
"""

# A template account and template transaction after the transactions, as GnuCash writes
# scheduled-transaction templates. The reader must stop before it; GnuCash itself requires
# this section before the schedxaction that references it (see `_SCHEDXACTIONS`).
_TEMPLATES = f"""<gnc:template-transactions>
<gnc:account version="2.0.0">
  <act:name>Template Root</act:name>
  <act:id type="guid">{TEMPLATE_ROOT_GUID}</act:id>
  <act:type>ROOT</act:type>
</gnc:account>
<gnc:account version="2.0.0">
  <act:name>Rent</act:name>
  <act:id type="guid">{TEMPLATE_ACCOUNT_GUID}</act:id>
  <act:type>BANK</act:type>
  <act:commodity>
    <cmdty:space>CURRENCY</cmdty:space>
    <cmdty:id>AUD</cmdty:id>
  </act:commodity>
  <act:commodity-scu>100</act:commodity-scu>
  <act:parent type="guid">{TEMPLATE_ROOT_GUID}</act:parent>
</gnc:account>
<gnc:transaction version="2.0.0">
  <trn:id type="guid">{TEMPLATE_TRANSACTION_GUID}</trn:id>
  <trn:currency>
    <cmdty:space>CURRENCY</cmdty:space>
    <cmdty:id>AUD</cmdty:id>
  </trn:currency>
  <trn:date-posted>
    <ts:date>2026-11-01 00:00:00 +0000</ts:date>
  </trn:date-posted>
  <trn:date-entered>
    <ts:date>2026-11-01 00:00:00 +0000</ts:date>
  </trn:date-entered>
  <trn:description>Rent</trn:description>
  <trn:slots>
    <slot>
      <slot:key>sched-xaction</slot:key>
      <slot:value type="frame"/>
    </slot>
  </trn:slots>
  <trn:splits>
    <trn:split>
      <split:id type="guid">{TEMPLATE_SPLIT_GUID}</split:id>
      <split:reconciled-state>n</split:reconciled-state>
      <split:value>0/100</split:value>
      <split:quantity>0/100</split:quantity>
      <split:account type="guid">{TEMPLATE_ACCOUNT_GUID}</split:account>
    </trn:split>
  </trn:splits>
</gnc:transaction>
</gnc:template-transactions>
"""

_FOOTER = "</gnc:book>\n</gnc-v2>\n"


def _slot(key: str, value_type: str, value: str) -> str:
    return (
        f"    <slot>\n      <slot:key>{key}</slot:key>\n"
        f'      <slot:value type="{value_type}">{value}</slot:value>\n    </slot>\n'
    )


def _bayes_map(tokens: dict[str, dict[str, int]]) -> str:
    """GnuCash's own Bayesian matching data (issue #5): token -> target guid -> count."""
    token_slots = "".join(
        f"            <slot>\n              <slot:key>{token}</slot:key>\n"
        '              <slot:value type="frame">\n'
        + "".join(
            f"                <slot>\n                  <slot:key>{guid}</slot:key>\n"
            f'                  <slot:value type="int64">{count}</slot:value>\n'
            "                </slot>\n"
            for guid, count in targets.items()
        )
        + "              </slot:value>\n            </slot>\n"
        for token, targets in tokens.items()
    )
    return (
        "    <slot>\n      <slot:key>import-map</slot:key>\n"
        '      <slot:value type="frame">\n'
        "        <slot>\n          <slot:key>import-map-bayes</slot:key>\n"
        f'          <slot:value type="frame">\n{token_slots}          </slot:value>\n'
        "        </slot>\n      </slot:value>\n    </slot>\n"
    )


# A representative mix for suggest_rules tests: one clean, unambiguous token (COFFEE); one
# below the minimum count (ONCE); one too short (AT); one amount-like (12.34); one
# reference-code-like token that is not a plain amount (000-111); one ambiguous across two
# live accounts (SHARED); one pointing only at a deleted account (GHOST).
_BAYES_MAP = _bayes_map(
    {
        "COFFEE": {SPARE_GUID: 5},
        "GROCER": {SPARE_GUID: 5},
        "ONCE": {SPARE_GUID: 1},
        "AT": {SPARE_GUID: 5},
        "12.34": {SPARE_GUID: 5},
        "000-111": {SPARE_GUID: 5},
        "SHARED": {SPARE_GUID: 4, BILLS_GUID: 4},
        "GHOST": {DELETED_GUID: 5},
    }
)


def _csv_map(entries: dict[str, str]) -> str:
    inner = "".join(
        f"            <slot>\n              <slot:key>{key}</slot:key>\n"
        f'              <slot:value type="guid">{guid}</slot:value>\n            </slot>\n'
        for key, guid in entries.items()
    )
    return (
        "    <slot>\n      <slot:key>import-map</slot:key>\n"
        '      <slot:value type="frame">\n'
        "        <slot>\n          <slot:key>csv-account-map</slot:key>\n"
        f'          <slot:value type="frame">\n{inner}          </slot:value>\n'
        "        </slot>\n      </slot:value>\n    </slot>\n"
    )


def _account(
    name: str,
    guid: str,
    account_type: str,
    parent: str | None,
    *,
    code: str | None = None,
    slots: str = "",
    lots: str = "",
) -> str:
    parts = [
        '<gnc:account version="2.0.0">\n',
        f"  <act:name>{name}</act:name>\n",
        f'  <act:id type="guid">{guid}</act:id>\n',
        f"  <act:type>{account_type}</act:type>\n",
    ]
    if account_type != "ROOT":
        parts.append(
            "  <act:commodity>\n    <cmdty:space>CURRENCY</cmdty:space>\n"
            "    <cmdty:id>AUD</cmdty:id>\n  </act:commodity>\n"
            "  <act:commodity-scu>100</act:commodity-scu>\n"
        )
    if code is not None:
        parts.append(f"  <act:code>{code}</act:code>\n")
    if slots:
        parts.append(f"  <act:slots>\n{slots}  </act:slots>\n")
    if parent is not None:
        parts.append(f'  <act:parent type="guid">{parent}</act:parent>\n')
    parts.append(lots)
    parts.append("</gnc:account>\n")
    return "".join(parts)


_LOTS = f"""  <act:lots>
    <gnc:lot version="2.0.0">
      <lot:id type="guid">{LOT_GUID}</lot:id>
      <lot:slots>
        <slot>
          <slot:key>title</slot:key>
          <slot:value type="string">Lot 1</slot:value>
        </slot>
      </lot:slots>
    </gnc:lot>
  </act:lots>
"""


def book_xml() -> str:
    """Return the synthetic book as XML text."""
    accounts = [
        _account("Root Account", ROOT_GUID, "ROOT", None),
        _account("Assets", ASSETS_GUID, "ASSET", ROOT_GUID),
        _account(
            "Bank",
            BANK_GUID,
            "BANK",
            ASSETS_GUID,
            code="000-555 666-777",
            slots=_slot("placeholder", "string", "true"),
        ),
        _account(
            "Everyday",
            EVERYDAY_GUID,
            "BANK",
            BANK_GUID,
            code="000-111 222333",
            slots=_BAYES_MAP,
        ),
        _account("Bills", BILLS_GUID, "BANK", BANK_GUID, code="444555"),
        _account("Old Savings", OLD_SAVINGS_GUID, "BANK", BANK_GUID, code="7777"),
        _account("Spare", SPARE_GUID, "BANK", BANK_GUID, code="8 7777"),
        _account(
            "Shares",
            SHARES_GUID,
            "STOCK",
            ASSETS_GUID,
            slots=_slot("notes", "string", "Holds lots"),
            lots=_LOTS,
        ),
        _account("Liabilities", LIABILITIES_GUID, "LIABILITY", ROOT_GUID),
        _account(
            "Home Loan",
            HOME_LOAN_GUID,
            "LIABILITY",
            LIABILITIES_GUID,
            slots=_csv_map({HOME_LOAN_NUMBER: HOME_LOAN_GUID, STALE_NUMBER: DELETED_GUID})
            + _slot("online_id", "string", HOME_LOAN_ONLINE_ID),
        ),
        _account("Imbalance-AUD", IMBALANCE_GUID, "BANK", ROOT_GUID),
    ]
    return (
        _HEADER
        + _PRICEDB
        + "".join(accounts)
        + _TRANSACTION
        + _BAYES_HISTORY_TRANSACTION
        + _TEMPLATES
        + _SCHEDXACTIONS
        + _FOOTER
    )


def write_book(path: Path, *, gzip: bool) -> Path:
    """Write the synthetic book to `path`, gzip-compressed like GnuCash's default or plain."""
    data = book_xml().encode("utf-8")
    path.write_bytes(gzip_module.compress(data) if gzip else data)
    return path
