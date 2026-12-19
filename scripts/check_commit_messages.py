#!/usr/bin/env python3
"""Check commit messages against the repo's commit-message standard.

The scope list is read from ``.claude/skills/commit-message/references/standard.md`` (its
"Domain scopes" and "Area scopes" bullets), so the standard stays the single source.
Commitizen only checks the type and subject shape; this adds scope, length, case, trailing
period, breaking-change, body-wrap and a heuristic imperative-mood rule. Body quality and
borderline mood calls stay with `commit-auditor`. Body lines over 72 columns fail at commit time (``--message-file``) but are
only warned about in ``--range`` mode, since reworded history means a rebase and force-push.

Usage:
    check_commit_messages.py --range main..HEAD   # every non-merge commit in the range
    check_commit_messages.py --message-file FILE     # one message (commit-msg hook)
Exit 0 when clean, 1 when any message breaks a rule.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STANDARD = ROOT / ".claude/skills/commit-message/references/standard.md"

TYPES = {
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
}
MAX_SUBJECT = 72
MAX_BODY_LINE = 72
TRAILER = re.compile(r"^(BREAKING CHANGE|[A-Za-z][A-Za-z-]*): ")
SUBJECT = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]*)\))?(?P<bang>!)?: (?P<desc>.+)$")
AUTO_PREFIXES = ("Merge ", 'Revert "', "fixup! ", "squash! ", "bump: version ")

# Imperative-mood heuristic: the first word of the description should be a base-form verb.
# It flags -ed / -ing / -s endings (added, adding, adds, updates) and a few known nouns that
# are easy to mistake for verbs. It cannot parse English, so both lists are escape hatches.
NOT_IMPERATIVE_NOUNS = {
    "fixture",
    "fixtures",
    "update",
    "updates",
    "change",
    "changes",
    "tweak",
    "tweaks",
}
IMPERATIVE_ALLOW = {
    "embed", "seed", "need", "feed", "speed", "proceed", "succeed", "exceed", "bleed", "shred",
    "bring", "bypass", "access", "process", "address", "focus", "canvas", "alias",
}  # fmt: skip


def area_scopes(standard: Path = STANDARD) -> set[str]:
    """Return the scopes listed in the standard's "Domain scopes" and "Area scopes" bullets."""
    text = standard.read_text(encoding="utf-8")
    block = text.split("## Scopes", 1)[1].split("Omit the scope", 1)[0]
    return set(re.findall(r"^- `([a-z0-9_-]+)`", block, re.M))


def imperative_mood_problem(desc: str) -> str | None:
    """Return a problem string if ``desc`` does not look like it opens with a base-form verb."""
    first = desc.split()[0].lower().rstrip(",:")
    if first in IMPERATIVE_ALLOW:
        return None
    if (
        first in NOT_IMPERATIVE_NOUNS
        or first.endswith(("ed", "ing"))
        or (first.endswith("s") and not first.endswith(("ss", "us", "is")))
    ):
        return f"description should start with an imperative verb, not {first!r}"
    return None


def subject_shape_problems(match: re.Match[str], subject: str, scopes: set[str]) -> list[str]:
    """Return the type/scope/length/case/mood/period rules a matched subject breaks."""
    problems: list[str] = []
    if match["type"] not in TYPES:
        problems.append(f"unknown type {match['type']!r}")
    if match["scope"] is not None and match["scope"] not in scopes:
        problems.append(f"unknown scope {match['scope']!r}")
    if len(subject) > MAX_SUBJECT:
        problems.append(f"subject is {len(subject)} characters (max {MAX_SUBJECT})")
    if not match["desc"][0].islower() and not match["desc"][0].isdigit():
        problems.append("description must start lower-case")
    mood_problem = imperative_mood_problem(match["desc"])
    if mood_problem:
        problems.append(mood_problem)
    if subject.endswith("."):
        problems.append("subject must not end with a period")
    return problems


def check_message(message: str, scopes: set[str]) -> list[str]:
    """Return the rules a commit message breaks (empty when it conforms)."""
    subject, _, rest = message.partition("\n")
    if subject.startswith(AUTO_PREFIXES):
        return []
    match = SUBJECT.match(subject)
    if not match:
        return [f"subject is not '<type>(<scope>)?!?: <description>': {subject!r}"]
    problems = subject_shape_problems(match, subject, scopes)
    if match["bang"] and "BREAKING CHANGE:" not in rest:
        problems.append("'!' needs a 'BREAKING CHANGE:' footer")
    if match["type"] == "revert" and not re.search(r"^(Refs|Revert): ", rest, re.M):
        problems.append("revert needs a 'Refs: <sha>' or 'Revert: <sha>' footer")
    return problems


def body_wrap_problems(message: str) -> list[str]:
    """Return body lines wider than 72 columns; trailers, indented code and bare URLs are exempt."""
    problems: list[str] = []
    for number, line in enumerate(message.splitlines()[1:], start=2):
        exempt = line.startswith((" ", "\t")) or TRAILER.match(line) or len(line.split()) <= 1
        if len(line) > MAX_BODY_LINE and not exempt:
            problems.append(f"line {number} is {len(line)} columns (body wraps at {MAX_BODY_LINE})")
    return problems


def commits_in_range(rev_range: str) -> list[tuple[str, str]]:
    """Return (short sha, full message) for each non-merge commit in the range.

    `--end-of-options` comes before `rev_range` so git can never parse it as an option
    (argument injection), even if it happens to start with ``-``. pythonsecurity:S8705
    false positive: its own flagged "source" is an HTTP request, which doesn't exist in
    this local CLI script; `rev_range` only ever comes from this script's own `--range`
    argument, and `--end-of-options` is the documented git-side fix for this exact class
    of issue, which the rule's taint analysis doesn't model.
    """
    out = subprocess.run(  # NOSONAR pythonsecurity:S8705
        ["git", "log", "--no-merges", "--format=%h%x1f%B%x1e", "--end-of-options", rev_range],
        check=True,
        capture_output=True,
        text=True,
        cwd=ROOT,
    ).stdout
    pairs = (entry.strip("\n").partition("\x1f") for entry in out.split("\x1e") if entry.strip())
    return [(sha.strip(), body.strip()) for sha, _, body in pairs]


def _print_problems(label: str, message: str, problems: list[str]) -> None:
    """Print `label`'s first line, then each problem indented, to stderr."""
    print(f"{label} {message.splitlines()[0] if message else ''}", file=sys.stderr)
    for problem in problems:
        print(f"  - {problem}", file=sys.stderr)


def _check_one(label: str, message: str, scopes: set[str], *, strict_wrap: bool) -> bool:
    """Check one commit message; return whether it breaks the standard.

    `strict_wrap` folds body-wrap problems into the failure (``--message-file``, checked at
    commit time); otherwise they are only a warning (``--range``, since fixing them means a
    rebase and force-push).
    """
    problems = check_message(message, scopes)
    wrap = body_wrap_problems(message)
    if strict_wrap:
        problems += wrap
    elif wrap:
        _print_problems(f"warning: {label}", message, wrap)
    if not problems:
        return False
    _print_problems(label, message, problems)
    return True


def main(argv: list[str] | None = None) -> int:
    """Check commit messages against the standard.

    Args:
        argv: Command-line arguments; ``None`` reads ``sys.argv``. Exactly one of
            ``--range`` or ``--message-file`` is required.

    Returns:
        ``0`` if every message conforms, ``1`` if any breaks the standard.
    """
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--range", dest="rev_range")
    group.add_argument("--message-file", type=Path)
    args = parser.parse_args(argv)

    scopes = area_scopes()
    if args.message_file:
        items = [("message", args.message_file.read_text(encoding="utf-8").strip())]
    else:
        items = commits_in_range(args.rev_range)

    failed = sum(
        _check_one(label, message, scopes, strict_wrap=bool(args.message_file))
        for label, message in items
    )
    if failed:
        print(
            f"{failed} commit message(s) break the standard (.claude/skills/commit-message/references/standard.md).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
