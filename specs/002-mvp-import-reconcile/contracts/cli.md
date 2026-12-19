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
```

### Behavior

- Without `--apply`, print duplicate classifications, reconciliation, proposed transactions and
  no write action. Exit 0 if preview is valid. Each possible duplicate is printed with its
  source file and line so the user can identify it to `--accept-possible-duplicate`.
- `--apply` performs a final duplicate and reconciliation check before backup and atomic write.
- `--accept-possible-duplicate SOURCE_FILE:LINE` accepts exactly one possible duplicate,
  identified by the source file and line it was reported at (FR-007, FR-015, D-006). Repeat the
  flag once per row to accept several; accepting one row never accepts another. A row not named
  by this flag stays excluded from the apply set and from reconciled marking even if other
  possible duplicates from the same run are accepted.
- An accepted `SOURCE_FILE:LINE` that does not match a possible duplicate from this run is a
  usage error (exit `2`).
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
