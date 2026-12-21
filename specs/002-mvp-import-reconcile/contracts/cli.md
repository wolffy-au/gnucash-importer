# CLI Contract: MVP Import and Reconcile

## Existing command

`gnucash-importer read ...` remains read-only and retains exit codes 0, 2 and 3.

## New import command

```text
gnucash-importer import EXPORT [EXPORT ...]
  --book BOOK
  [--formats FILE]
  [--format NAME]
  [--account FULL:ACCOUNT:NAME]
  [--apply]
  [--accept-possible-duplicate SOURCE_FILE:LINE [--accept-possible-duplicate SOURCE_FILE:LINE ...]]
  [--skip-unreconciled-accounts]
```

### Behavior

- Without `--apply`, print duplicate classifications, reconciliation, proposed transactions and
  no write action. Exit 0 if preview is valid. Each possible duplicate is printed with its
  source file and line so the user can identify it to `--accept-possible-duplicate`.
- `--apply` performs a final duplicate and reconciliation check before backup and atomic write.
- `--skip-unreconciled-accounts` changes how the FR-011 block applies when more than one
  account is mapped in the run: instead of blocking the whole `--apply` on any one account
  that would introduce a new mismatch, that account's rows (new rows, transfer pairs,
  categorisations and amount-mismatch corrections alike) are named under "Skipping accounts
  with an unresolved reconciliation mismatch" and excluded from the write; every other
  account's rows are written normally. Without the flag, behaviour is unchanged: one
  mismatching account still blocks the entire apply with exit code `4`.
- `--accept-possible-duplicate SOURCE_FILE:LINE` accepts exactly one possible duplicate,
  identified by the source file and line it was reported at (FR-007, FR-015, D-006). Repeat the
  flag once per row to accept several; accepting one row never accepts another. A row not named
  by this flag stays excluded from the apply set and from reconciled marking even if other
  possible duplicates from the same run are accepted.
- An accepted `SOURCE_FILE:LINE` that does not match a possible duplicate from this run is a
  usage error (exit `2`).
- A row whose bank id matches an `online_id` on a split in a different account than it was
  mapped to is printed under "Probable account mis-mappings" (issue #7); it still imports as
  `NEW`, this is a warning to review the account mapping, not a block.
- A mismatch blocks `--apply` with a non-zero reconciliation exit code.
- GnuCash lock presence blocks apply with no book modification.
- A format without balance data reports reconciliation unavailable.

### Output privacy

Account numbers and `online_id` values are never displayed beyond the final four digits.
The full values may be used only for internal matching.

### Exit codes

- `0`: preview succeeded or apply completed with reconciliation agreement
- `2`: usage error (including an unrecognised `--accept-possible-duplicate` target) or lock error
- `3`: invalid export, format or book content
- `4`: reconciliation mismatch, pre-write or post-write (FR-011, FR-022). On a post-write
  mismatch the written transactions remain in the book; the run is still reported as failed.

## New reconcile command

```text
gnucash-importer reconcile EXPORT [EXPORT ...]
  --book BOOK
  [--formats FILE]
  [--format NAME]
  [--account FULL:ACCOUNT:NAME]
  [--apply]
  [--accept-possible-duplicate SOURCE_FILE:LINE [--accept-possible-duplicate SOURCE_FILE:LINE ...]]
```

### Behavior

- Takes the same export, book, format and account options as `import`, so it identifies the
  same tool-imported splits the matching `import` run would have written.
- Without `--apply`, preview which matched splits would be marked reconciled; no write action
  (FR-023, FR-024).
- `--apply` sets reconciled state `y` and the statement date only on matched splits this tool
  imported (D-004, option B). It never amends reconciled state or date on existing hand-entered
  splits, and never touches any split belonging to an unaccepted possible duplicate (FR-007).
- Apply proceeds only when the account's reconciled balance agrees exactly with the bank closing
  balance (FR-024); otherwise no split is marked and the run reports the mismatch.
- `--accept-possible-duplicate` has the same per-row, source-file-and-line semantics as on
  `import`: a possible duplicate's matched split is never marked reconciled unless accepted here.
- GnuCash lock presence blocks apply with no book modification.

### Exit codes

Same as `import`: `0` on a successful preview or apply, `2` on usage or lock error, `3` on
invalid export/format/book content, `4` when the account's reconciled balance disagrees with the
bank closing balance.
