# CLI Contract: Per-Account Skip on Apply

Extends `specs/002-mvp-import-reconcile/contracts/cli.md`'s `import` command. Independent of,
and composable with, `specs/003-imbalance-adjustment`'s `--allow-imbalance-adjustment`. The
`read` and `reconcile` commands are unchanged by this feature.

## `import` command (extended)

```text
gnucash-importer import EXPORT [EXPORT ...]
  --book BOOK
  [--formats FILE]
  [--format NAME]
  [--account FULL:ACCOUNT:NAME]
  [--apply]
  [--accept-possible-duplicate SOURCE_FILE:LINE [--accept-possible-duplicate SOURCE_FILE:LINE ...]]
  [--allow-imbalance-adjustment]
  [--rules RULES]
  [--skip-unreconciled-accounts]
```

### New flag: `--skip-unreconciled-accounts`

- Has an effect in both dry-run preview and `--apply` (FR-004): a preview always reports which
  accounts would be excluded, whether or not `--apply` is also given.
- With one or more mapped accounts that would introduce a new reconciliation mismatch, excludes
  each such account's new rows, transfer pairs (either leg), categorisation outcomes and (with
  `--allow-imbalance-adjustment`) corrections from the write, while every other account's rows
  are written normally in the same run (FR-002, FR-003).
- With no account that would introduce a new mismatch, has no observable effect (FR-005).
- Without this flag, `--apply` behaves exactly as `specs/002-mvp-import-reconcile` FR-011 and
  `specs/003-imbalance-adjustment` FR-002: one mismatching account blocks the whole run with
  exit code `4` and no change to the book (FR-001).
- Never modifies, corrects or otherwise touches any existing transaction or split (FR-006): it
  only withholds what this run would have written for an excluded account.

### Output (extended)

- When one or more accounts would be excluded, a new section — distinct from the per-account
  reconciliation lines already printed — names each one by full account name, under a heading
  identifying it as the `--skip-unreconciled-accounts` exclusion (FR-004).
- The normal "Wrote N transaction(s); backup at PATH" line counts only what was actually
  written; it is unaffected by which accounts were excluded.

### Exit codes (extended)

- `0`: preview succeeded, or apply completed with reconciliation agreement for every
  non-excluded account — including a run where every mapped account was excluded and nothing
  was written, since there is nothing left to refuse.
- `4`: unchanged from `specs/002-mvp-import-reconcile` — reconciliation mismatch, pre-write or
  post-write — for any account this flag did not exclude. An excluded account is never the
  cause of exit code `4` (FR-004).
