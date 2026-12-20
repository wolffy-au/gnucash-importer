# Phase 1 Data Model: Opt-In Split Correction

Extends `specs/002-mvp-import-reconcile/data-model.md`'s types in `models.py`. Three changes
are new (below); every other type (`BookAccount`, `ImportedTransaction`, `ExistingSplit`,
`ExistingTransaction`, `ReconciliationResult`) is unchanged.

## `DuplicateClassification` (extended)

```python
class DuplicateClassification(StrEnum):
    NEW = "NEW"
    DUPLICATE = "DUPLICATE"
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"
    AMOUNT_MISMATCH = "AMOUNT_MISMATCH"  # new (FR-001)
```

- **Meaning**: an incoming row matches an unconsumed, `online_id`-free existing split's
  account, within the duplicate-detection date window (`POSSIBLE_DUPLICATE_DAYS`), and by
  exact normalised description — same matching rule as today's exact-match tier — but the
  amount differs.
- **Precedence**: checked after bank-id match and the amount+date+description exact/possible
  tiers; a split already consumed by any tier is never also an `AMOUNT_MISMATCH` candidate
  (count-aware, FR-001).
- **Consumption**: like `DUPLICATE`, matching this tier consumes the matched split so a second
  incoming row cannot also claim it (edge case in `spec.md`).

## `DuplicateResult` (extended)

```python
@dataclass(frozen=True, slots=True)
class DuplicateResult:
    classification: DuplicateClassification
    incoming: ImportedTransaction
    matched_splits: tuple[ExistingSplit, ...] = ()
    reason: str = ""
    matched_transaction_guid: str | None = None  # new (D-002); set only for AMOUNT_MISMATCH
```

- **New field**: `matched_transaction_guid` — the owning `ExistingTransaction.guid` of
  `matched_splits[0]`, needed by `import_write.correct_amount_mismatches` to locate the
  `<gnc:transaction>` element to patch. `None` for every other classification; never read for
  them.
- **Validation**: `AMOUNT_MISMATCH` MUST carry exactly one `matched_splits` entry and a
  non-`None` `matched_transaction_guid`; this is enforced where the result is constructed in
  `duplicate.py`, not by the dataclass itself (consistent with how `DUPLICATE`'s one-split
  invariant is enforced today).

## `ImportBatch` (extended)

```python
@dataclass(frozen=True, slots=True)
class ImportBatch:
    exports: tuple[Path, ...]
    new_rows: tuple[ImportedTransaction, ...]
    accepted_possible_duplicates: tuple[ImportedTransaction, ...] = ()
    transactions: tuple[ImportedTransaction, ...] = ()
    corrections: tuple[DuplicateResult, ...] = ()  # new (D-005); the AMOUNT_MISMATCH results resolved this run
    backup_path: Path | None = None
```

- **New field**: `corrections` — every `AMOUNT_MISMATCH` `DuplicateResult` actually resolved
  in the run (FR-007). Empty when `--allow-imbalance-adjustment` was not given, or when no
  candidate existed. Satisfies "traceable to the import batch…exactly as every other write
  this tool makes" the same way `transactions` already does for ordinary writes (D-005).
- **Derivable from it**: the corrected account (`result.incoming.account`), old amount
  (`result.matched_splits[0].amount`) and new amount (`result.incoming.amount`) used by both
  the Amount correction entity below and the post-apply CLI reporting (FR-010).

## New entity: Amount correction (conceptual only — no new dataclass)

Not a new Python type. One `AMOUNT_MISMATCH` `DuplicateResult`, read directly by
`import_write.correct_amount_mismatches`, produces:

| Field | Source | Notes |
|---|---|---|
| `transaction_guid` | `DuplicateResult.matched_transaction_guid` | locates the `<gnc:transaction>` to patch |
| `split_guid` | `matched_splits[0].guid` | locates the `<trn:split>` to correct |
| `old_amount` | `matched_splits[0].amount` | for the memo and CLI reporting |
| `new_amount` | `incoming.amount` | written to the corrected split's `<split:value>`/`<split:quantity>` |
| `imbalance_amount` | `old_amount - new_amount` | the new split's value, keeping the transaction balanced |
| `memo` | computed | `"Import adjustment - needs review: corrected from {old_amount} to {new_amount}"` (FR-005) |

No field of `ExistingSplit`/`ExistingTransaction` changes shape; the correction is applied
directly to the book's XML text, the same way `mark_imported_reconciled` applies a
reconciled-state change without rebuilding any dataclass.

## State transitions (one incoming row)

```text
Candidate
  -> Duplicate            (bank id, or amount+date+description exact match; unchanged)
  -> PossibleDuplicate    (amount+date match, description differs; unchanged)
  -> AmountMismatch       (date+description match an unconsumed, online_id-free split;
                            amount differs) [new]
       -> Unresolved      (--allow-imbalance-adjustment not given; may block --apply)
       -> Corrected       (--allow-imbalance-adjustment given: split amount rewritten,
                            one new Imbalance split added; incoming row itself not written)
  -> New                  (no match of any kind; unchanged)
```

See `diagrams/state-incoming-row-correction.puml` in `spec.md` for the diagram this table
mirrors.

## Design-level class diagram

![Design-level class diagram of the extended duplicate/write types](diagrams/class-data-model.svg)

*Design: the three extensions (`DuplicateClassification.AMOUNT_MISMATCH`,
`DuplicateResult.matched_transaction_guid`, `ImportBatch.corrections`) and the one new
function, `correct_amount_mismatches`, against the unchanged existing types. Source:
[`diagrams/class-data-model.puml`](diagrams/class-data-model.puml).*
