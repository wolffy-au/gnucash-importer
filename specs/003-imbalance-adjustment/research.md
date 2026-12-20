# Phase 0 Research: Opt-In Split Correction

No `NEEDS CLARIFICATION` markers remain in `plan.md`'s Technical Context: every unknown was
already resolved during `/speckit-clarify` (see `spec.md`'s Clarifications section) or is
settled below by reading the existing code this feature extends.

## D-001: Does `reconcile.py` need any new logic?

- **Decision**: No. `reconcile.py` stays untouched.
- **Rationale**: `reconcile.py` computes `closing_book` from whatever the book and the
  proposed write batch already contain (`_book_balance` plus the rows about to be written); it
  has no knowledge of *why* a split has the amount it has. Once `import_write.py` has
  corrected a split in place, `reconcile.py`'s existing per-account math simply sees a
  different, already-consistent book — exactly as if the split had always held the bank's
  figure. No new field, branch or module is needed.
- **Alternatives considered**: Teaching `reconcile.py` about `AMOUNT_MISMATCH` directly
  (computing an account-level "would-be-corrected" balance) was the original, now-superseded
  design (see `spec.md`'s Clarifications). Rejected: it duplicated row-level matching
  information `duplicate.py` already owns, and it couldn't express "correct this one
  transaction's split," only an account-level total.

## D-002: How does a `DuplicateResult` identify the existing transaction to correct?

- **Decision**: Extend `DuplicateResult` with one new field, `matched_transaction_guid: str |
  None = None`, set only for `AMOUNT_MISMATCH`. `matched_splits` continues to hold the one
  matched `ExistingSplit`, as it does for `DUPLICATE`/`POSSIBLE_DUPLICATE` today.
- **Rationale**: `duplicate.py`'s `_find_amount_date_description_matches` already has the
  matching `ExistingTransaction` in scope (it reads `transaction.date` and
  `transaction.description`) but today discards it once a split is chosen — `DuplicateResult`
  has no way to point back to the owning transaction, which `import_write.py`'s new
  correction function needs to locate the `<gnc:transaction>` element to patch. Adding one
  field is the minimal change; it does not touch any other classification's shape or
  `ReconciliationResult`.
- **Alternatives considered**: Looking the transaction back up by scanning for the split guid
  inside `import_write.py` (no new field) was rejected: it would require a second read pass
  over the book's transactions that `duplicate.py` has already done once, and ties
  `import_write.py` to knowledge of split-to-transaction containment that `duplicate.py`
  already holds.

## D-003: How does `import_write.py` correct a split and add one new split, without a full tree rewrite?

- **Decision**: One new function, `correct_amount_mismatches`, following
  `mark_imported_reconciled`'s existing technique exactly: for each correction, a single
  non-greedy regex locates the `<gnc:transaction>...</gnc:transaction>` block by the matched
  transaction's guid, a second locates the target `<trn:split>...</trn:split>` by split guid
  within it, replaces that split's `<split:value>`/`<split:quantity>` text, and inserts one new
  `<trn:split>` element (built the same way `_transaction_xml` already builds an Imbalance
  split, reusing `_fraction`, `_xml_escape`, `_guid`) immediately before the matched
  transaction's closing `</trn:splits>`. One `backup_book` + `atomic_replace` covers every
  correction and the batch's normal new rows in the same run, exactly as `apply_import`
  already does for multiple new rows in one call.
- **Rationale**: This is the same proven, minimal text-splice approach the write path already
  uses for every other write (D-001 of `specs/002-mvp-import-reconcile`: no `gnewcash`, no
  full-tree rewrite). `mark_imported_reconciled` is the direct precedent for patching a field
  inside an existing, located split; this only adds "and insert a sibling element after it,"
  the same primitive `apply_import` already uses to insert a whole new `<gnc:transaction>`.
- **Alternatives considered**: Parsing the whole book into an `ElementTree`, mutating it, and
  re-serializing was rejected for the same reason `gnewcash` was dropped (research.md,
  `specs/002-mvp-import-reconcile`): re-serializing risks whitespace/formatting drift across
  every untouched element, for a capability a targeted regex splice already provides.

## D-004: How is an `AMOUNT_MISMATCH` candidate reported before and after `--apply`?

- **Decision**: Reuse the existing CLI reporting structure (`summary.py`/`cli.py`'s existing
  preview and post-apply sections for `POSSIBLE_DUPLICATE` rows) and add one more labelled
  group for `AMOUNT_MISMATCH`, naming the account, old amount and new amount per candidate,
  in both the dry-run preview and the final "Wrote N transaction(s)" success line.
- **Rationale**: FR-009/FR-010 require this reporting; the existing possible-duplicate
  reporting path already prints one line per row with account and amount, so no new output
  format is needed, only one more classification's rows routed through it.
- **Alternatives considered**: A separate report file or log was rejected — out of scope, and
  unnecessary given the existing CLI output already serves this purpose for every other
  classification tier.

## D-005: How is a correction traceable to the import batch (FR-007)?

- **Decision**: Extend `ImportBatch` with one new field, `corrections: tuple[DuplicateResult,
  ...] = ()`, populated with the `AMOUNT_MISMATCH` `DuplicateResult`s actually resolved in the
  run. `apply_batch` (or its caller in `cli.py`) sets it the same way it already sets
  `transactions` for ordinary writes.
- **Rationale**: `ImportBatch.new_rows`/`.transactions` are how every other write this tool
  makes is already "traceable to the import batch" (FR-007's own phrase, "exactly as every
  other write this tool makes"): each is a field on the batch record naming exactly what was
  written. A correction is not an `ImportedTransaction` (FR-004c: the incoming row is never
  written as its own transaction), so it cannot reuse those fields; it needs its own, holding
  the `DuplicateResult`s that drove it, from which the corrected account, old amount and new
  amount are all derivable for CLI reporting (D-004) without recomputing anything.
- **Alternatives considered**: Treating "traceable" as already satisfied by the run's backup
  file and CLI output alone (no new field) was rejected: `backup_path` names where the book
  was before the run, not what changed within it, and leaving this implicit would mean the
  only machine-readable record of which rows caused a correction was stdout text, unlike every
  other write this tool makes.
