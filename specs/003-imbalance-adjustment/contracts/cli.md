# CLI Contract: Opt-In Split Correction

Extends `specs/002-mvp-import-reconcile/contracts/cli.md`'s `import` command. The `read` and
`reconcile` commands are unchanged by this feature.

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
```

### New flag: `--allow-imbalance-adjustment`

- Has no effect without `--apply` (FR-002): in a dry-run preview, every `AMOUNT_MISMATCH`
  candidate is reported with account, old amount and new amount regardless of whether this
  flag is given, so the user can decide whether to add it (FR-009).
- With `--apply` and no `AMOUNT_MISMATCH` candidates in the run, has no observable effect
  (FR-012).
- With `--apply` and one or more `AMOUNT_MISMATCH` candidates, authorizes correcting every one
  of them — no per-row naming, unlike `--accept-possible-duplicate` (FR-003): for each, the
  matched existing split's amount is rewritten to the incoming row's amount and one new,
  review-flagged split is added to that transaction in Imbalance (FR-004, FR-005).
- Without this flag, `--apply` behaves exactly as `specs/002-mvp-import-reconcile`: an
  `AMOUNT_MISMATCH` row is reported but not written, and a resulting account-level
  reconciliation mismatch still blocks the write with exit code `4` and no change to the book
  (FR-002).
- A split already carrying an `online_id` is never a candidate this flag can touch (FR-006),
  whether or not the flag is given.

### Output (extended)

- The dry-run preview's classification counts (per `print_duplicate_preview`) now include an
  `AMOUNT_MISMATCH` line; a new section beneath it names each candidate's account, old amount
  and new amount, followed by its source file:line, date and narrative in parentheses, the
  same way possible duplicates are already listed (FR-009).
- A successful apply's final line (today: `Wrote N transaction(s); backup at PATH`) is followed
  by one line per corrected split naming the account, old amount and new amount, whenever one
  or more corrections were made (FR-010).
- Output privacy is unchanged: account numbers and `online_id` values are shown only masked to
  their last 4 characters; amounts are shown in full, as they already are for every other
  reconciliation and duplicate line.

### Exit codes (unchanged)

- `0`: preview succeeded, or apply completed with reconciliation agreement (corrections
  included).
- `2`: usage error or lock error.
- `3`: invalid export, format or book content.
- `4`: reconciliation mismatch, pre-write or post-write. A post-write mismatch leaves every
  write made in the run — new rows and corrections alike — in the book (FR-011).
