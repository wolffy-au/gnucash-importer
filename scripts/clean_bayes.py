"""One-off cleanup of a real book's import-map-bayes data (issue #5, flat-KVP form only).

Surgical text removal: finds each `import-map-bayes/<token>/<guid>` flat slot via regex and
deletes only the matched blocks, leaving every other byte of the file untouched. Never
overwrites the input; always writes to --out. Dry-run by default (reports what *would* be
deleted); pass --apply to actually write --out.

Usage (from the repo root, inside the Poetry venv):
  poetry run python scripts/clean_bayes.py --book <path> --out <path> [--apply]
"""

import argparse
import gzip
import re
from datetime import date
from pathlib import Path

from gnucash_importer.book import load_book_accounts, load_existing_transactions

AMOUNT_LIKE = re.compile(r"^\$?-?\d+(?:[.,]\d+)?%?$")
NUMERIC_OR_ID_LIKE = re.compile(r"^[#$]?-?[\d.,/-]+$")
MIN_TOKEN_LENGTH = 3
STALE_AFTER_DAYS = 730  # ~24 months (approximate: no calendar-month arithmetic needed here)

GUID = r"[0-9a-f]{32}"
FLAT_SLOT = re.compile(
    rf"<slot>\s*<slot:key>import-map-bayes/(?P<token>.*?)/(?P<guid>{GUID})</slot:key>"
    rf"\s*<slot:value[^>]*>(?P<count>-?\d+)</slot:value>\s*</slot>\n?",
    re.DOTALL,
)

GZIP_MAGIC = b"\x1f\x8b"


def last_seen_dates(book_path: Path) -> list[tuple[str, date]]:
    """Every transaction's (casefolded description, date), for a token recency scan.

    GnuCash's own Bayesian tokeniser stems/truncates words ("deposi" from "DEPOSIT",
    "TRANSPORT" from "TRANSPORTFORNSW"), so an exact word-for-word re-tokenisation would
    miss real occurrences. Using substring containment against the full description is a
    conservative approximation: it only ever finds a token *more* often than exact
    re-tokenisation would, so it never wrongly calls a token stale.
    """
    transactions = load_existing_transactions(book_path)
    return [(t.description.casefold(), t.date) for t in transactions]


def token_last_seen(token: str, descriptions: list[tuple[str, date]]) -> date | None:
    """The most recent date `token` appears (as a substring) in any transaction description."""
    folded = token.strip().casefold()
    seen = [d for description, d in descriptions if folded in description]
    return max(seen) if seen else None


def should_drop(
    token: str,
    guid: str,
    count: int,
    valid_guids: set[str],
    descriptions: list[tuple[str, date]],
    as_of: date,
    recency_cache: dict[str, date | None],
) -> str | None:
    """Return the drop reason, or None to keep this entry."""
    stripped = token.strip()
    if len(stripped) < MIN_TOKEN_LENGTH:
        return "too short"
    if AMOUNT_LIKE.match(stripped):
        return "amount-like"
    if NUMERIC_OR_ID_LIKE.match(stripped):
        return "numeric/id-like"
    if guid not in valid_guids:
        return "dead target account"
    if count == 1:
        return "seen only once"
    folded = stripped.casefold()
    if folded not in recency_cache:
        recency_cache[folded] = token_last_seen(stripped, descriptions)
    last_seen = recency_cache[folded]
    if last_seen is None:
        return "never found in any register (orphaned)"
    if (as_of - last_seen).days > STALE_AFTER_DAYS:
        return "stale (unseen in registers for 24+ months)"
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", required=True, type=Path, help="GnuCash XML book to read")
    parser.add_argument("--out", required=True, type=Path, help="path to write the cleaned copy to")
    parser.add_argument("--apply", action="store_true", help="write --out; dry-run otherwise")
    args = parser.parse_args()

    accounts = load_book_accounts(args.book)
    valid_guids = set(accounts.by_guid)
    descriptions = last_seen_dates(args.book)
    as_of = max((d for _, d in descriptions), default=date.today())
    print(f"Recency anchor (latest transaction date in this book): {as_of}")

    raw = args.book.read_bytes()
    compressed = raw[: len(GZIP_MAGIC)] == GZIP_MAGIC
    text = gzip.decompress(raw).decode("utf-8") if compressed else raw.decode("utf-8")

    kept = 0
    dropped = 0
    reasons: dict[str, int] = {}
    recency_cache: dict[str, date | None] = {}

    def _decide(match: re.Match[str]) -> str:
        nonlocal kept, dropped
        token, guid, count = match.group("token"), match.group("guid"), int(match.group("count"))
        reason = should_drop(token, guid, count, valid_guids, descriptions, as_of, recency_cache)
        if reason is None:
            kept += 1
            return match.group(0)
        dropped += 1
        reasons[reason] = reasons.get(reason, 0) + 1
        return ""

    new_text = FLAT_SLOT.sub(_decide, text)

    total = kept + dropped
    print(f"Book: {args.book}")
    print(f"import-map-bayes flat entries found: {total}")
    print(f"  kept:    {kept} ({100 * kept / total:.0f}%)" if total else "  kept: 0")
    print(f"  dropped: {dropped} ({100 * dropped / total:.0f}%)" if total else "  dropped: 0")
    for reason, count in sorted(reasons.items(), key=lambda kv: -kv[1]):
        print(f"    - {reason}: {count}")

    if not args.apply:
        print("\nDry run only (pass --apply to write --out). Nothing written.")
        return

    new_raw = gzip.compress(new_text.encode("utf-8")) if compressed else new_text.encode("utf-8")
    args.out.write_bytes(new_raw)
    print(f"\nWrote cleaned copy to {args.out}")


if __name__ == "__main__":
    main()
