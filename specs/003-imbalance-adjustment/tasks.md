# Tasks: Opt-In Split Correction for Identified Reconciliation Mismatches

**Input**: Design documents from `/specs/003-imbalance-adjustment/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, quickstart.md

**Organization**: Tasks are grouped by user story so US1 (correction) and US2 (finding and
reporting a correction) can be delivered and tested independently, per `spec.md`.

## Phase 1: Setup

- [X] T001 [P] Add an `AMOUNT_MISMATCH` fixture scenario — one hand-entered split with no
  `online_id` (reuse the existing "Opening balance" transaction in
  `tests/fixtures/parser_book.py`) and a matching CSV row with the bank's real, different
  amount — in `tests/fixtures/parser-amount-mismatch.csv`

## Phase 2: Foundational

**Purpose**: Classification is shared infrastructure both user stories build on.

- [X] T002 Add `DuplicateClassification.AMOUNT_MISMATCH`, `DuplicateResult.
  matched_transaction_guid` and `ImportBatch.corrections` (`data-model.md` `DuplicateResult.
  classification`, `DuplicateResult.matched_transaction_guid`, `ImportBatch.corrections`) in
  `src/gnucash_importer/models.py`
- [X] T003 [P] Test `AMOUNT_MISMATCH` classification: an unconsumed, `online_id`-free split
  matching an incoming row's date window and exact normalised description, but not its
  amount (`data-model.md` `DuplicateResult.classification`) in `tests/test_duplicate.py`
- [X] T004 [P] Test a split already carrying an `online_id` is never claimed as an
  `AMOUNT_MISMATCH` candidate (`data-model.md` `ExistingSplit.online_id`, FR-006) in
  `tests/test_duplicate.py`
- [X] T005 [P] Test count-aware consumption: a split claimed by `AMOUNT_MISMATCH` is
  unavailable to a second incoming row (edge case in `spec.md`) in `tests/test_duplicate.py`
- [X] T006 Implement the `AMOUNT_MISMATCH` matching branch, consuming the matched split and
  setting `DuplicateResult.matched_transaction_guid` from its owning `ExistingTransaction.guid`
  (`data-model.md` `DuplicateResult.classification`, `DuplicateResult.
  matched_transaction_guid`; depends on T002), in `src/gnucash_importer/duplicate.py`

**Checkpoint**: Classification ready; both user stories can build on it independently.

## Phase 3: User Story 1 - Opt in to correcting an identified mismatch instead of being blocked (Priority: P1)

**Goal**: Add `--allow-imbalance-adjustment` and the write-time correction it authorizes.

**Independent Test**: Run the same import twice against a book with one `AMOUNT_MISMATCH`
candidate, once without and once with the flag; confirm the first run writes nothing and
fails exactly as `specs/002-mvp-import-reconcile`, and the second corrects the matched split,
adds one Imbalance split, and reconciles.

### Tests for User Story 1

- [X] T007 [P] [US1] Test `correct_amount_mismatches` rewrites one split's `amount`
  (`data-model.md` Amount correction `new_amount`) and adds exactly one new split in Imbalance
  for `imbalance_amount`, with every other byte of the book unchanged, on a plain book, in
  `tests/test_import_write.py`
- [X] T008 [P] [US1] Test the same round trip on a gzip book in `tests/test_import_write.py`
- [X] T009 [P] [US1] Test `--apply` without `--allow-imbalance-adjustment` leaves an
  `AMOUNT_MISMATCH` candidate unwritten and a resulting mismatch still blocks with exit code
  `EXIT_RECONCILIATION` and no change to the book (FR-002) in `tests/test_cli.py`
- [X] T010 [P] [US1] Test `--apply --allow-imbalance-adjustment` corrects every candidate in
  one run with no per-row naming (FR-003), the account reconciles afterward, and the run's
  `ImportBatch.corrections` names exactly the `AMOUNT_MISMATCH` results resolved (`data-model.md`
  `ImportBatch.corrections`; FR-007) in `tests/test_cli.py`
- [X] T011 [P] [US1] Test `--allow-imbalance-adjustment` has no observable effect on a run
  with no `AMOUNT_MISMATCH` candidates (FR-012) in `tests/test_cli.py`
- [X] T012 [P] [US1] Test a post-write reconciliation mismatch after a correction still
  reports failure, leaving every write (corrections and new rows) in place (FR-011) in
  `tests/test_cli.py`

### Implementation for User Story 1

- [X] T013 [US1] Implement `correct_amount_mismatches` in
  `src/gnucash_importer/import_write.py`: locate the `<gnc:transaction>` by
  `matched_transaction_guid`, locate and rewrite the matched `<trn:split>`'s `<split:value>`/
  `<split:quantity>` to `new_amount`, and insert one new `<trn:split>` in Imbalance for
  `imbalance_amount` with the review-flagging memo (`data-model.md` Amount correction
  `old_amount`, `new_amount`, `imbalance_amount`, `memo`; FR-004, FR-005; research.md D-003)
  — depends on T002, T006
- [X] T014 [US1] Add the `--allow-imbalance-adjustment` flag to the argument parser, call
  `correct_amount_mismatches` for every `AMOUNT_MISMATCH` result before the normal new-row
  write within the same backup/atomic-replace run, and record the resolved results on
  `ImportBatch.corrections` (`data-model.md` `ImportBatch.corrections`; FR-007) in
  `src/gnucash_importer/cli.py` — depends on T013
- [X] T015 [US1] Re-run post-write reconciliation against the corrected book and route a
  remaining mismatch to the existing failure path (FR-011) in `src/gnucash_importer/cli.py` —
  depends on T014

**Checkpoint**: User Story 1 is independently functional — correction works end to end behind
the flag; behaviour without the flag is unchanged.

## Phase 4: User Story 2 - Find and fix what was corrected, later (Priority: P1)

**Goal**: Report every `AMOUNT_MISMATCH` candidate in the dry-run preview, and every
correction made, in the post-apply success output.

**Independent Test**: Grep a preview's and a successful adjusted apply's stdout for the
account and old/new amounts, without needing to open the book.

### Tests for User Story 2

- [X] T016 [P] [US2] Test the dry-run preview lists each `AMOUNT_MISMATCH` candidate's
  account, old amount and new amount (FR-009) in `tests/test_cli.py`
- [X] T017 [P] [US2] Test a successful adjusted apply's final output names every corrected
  account, old amount and new amount alongside the existing "Wrote N transaction(s)" count
  (FR-010) in `tests/test_cli.py`
- [X] T018 [P] [US2] Test account numbers and `online_id` values stay masked to their last 4
  characters in the new `AMOUNT_MISMATCH` preview and summary lines, consistent with existing
  output (Constitution V) in `tests/test_cli.py`

### Implementation for User Story 2

- [X] T019 [US2] Add the `AMOUNT_MISMATCH` section to `print_duplicate_preview`, naming each
  candidate's account, old amount and new amount (FR-009) in `src/gnucash_importer/cli.py` —
  depends on T006
- [X] T020 [US2] Add the corrected-account lines (old and new amount, derived from
  `ImportBatch.corrections`) to the post-apply success output, alongside the existing "Wrote N
  transaction(s)" line (`data-model.md` `ImportBatch.corrections`; FR-010) in
  `src/gnucash_importer/cli.py` — depends on T014

**Checkpoint**: Both user stories are independently functional; a run can be understood from
its own output alone, without opening GnuCash.

## Phase 5: Polish & Cross-Cutting Concerns

- [X] T021 [P] Document `--allow-imbalance-adjustment` in the `import` command section of
  `README.md`, matching the existing `--accept-possible-duplicate` documentation style
- [ ] T022 Run `specs/003-imbalance-adjustment/quickstart.md` end to end against a scratch
  book and confirm every expected output line

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies.
- **Foundational (Phase 2)**: Depends on Setup; BLOCKS both user stories.
- **User Story 1 (Phase 3)**: Depends on Foundational. Independent of User Story 2.
- **User Story 2 (Phase 4)**: Depends on Foundational (T006, for the candidates it reports)
  and on T014 (the flag it reports the effect of); independently testable from User Story 1's
  own write-path tests, since T016/T018 only need candidates to exist, not corrected.
- **Polish (Phase 5)**: Depends on both user stories being complete.

### Within Each User Story

- Tests are written first and must fail before their implementation task.
- `import_write.py` changes (T013) before `cli.py` wiring (T014).
- `cli.py` wiring (T014) before reconciliation re-check (T015) and before US2's success-line
  reporting (T020).

### Parallel Opportunities

- T003, T004, T005 (all in `tests/test_duplicate.py`, no shared state) run in parallel.
- T007, T008 (different book fixtures, same test file but independent cases) run in parallel.
- T009, T010, T011, T012 (independent CLI scenarios) run in parallel.
- T016, T017, T018 (independent CLI scenarios) run in parallel.
- Once T006 lands, User Story 1's and User Story 2's test tasks can be written in parallel by
  different contributors; their implementation tasks share `cli.py` and should not be edited
  concurrently (T014 before T020).

## Parallel Example: Foundational classification tests

```bash
Task: "Test AMOUNT_MISMATCH classification in tests/test_duplicate.py"
Task: "Test a split with online_id is never claimed in tests/test_duplicate.py"
Task: "Test count-aware consumption in tests/test_duplicate.py"
```

## Implementation Strategy

### MVP First (User Story 1 only)

1. Complete Phase 1: Setup.
2. Complete Phase 2: Foundational (classification) — blocks both stories.
3. Complete Phase 3: User Story 1 — correction works end to end behind the flag, with no
   reporting beyond what the existing exit code and "Wrote N transaction(s)" line already say.
4. **STOP and VALIDATE**: run the Independent Test for User Story 1.

### Incremental Delivery

1. Setup + Foundational → classification ready.
2. Add User Story 1 → test independently → correction is usable, if silent about *which*
   accounts it touched beyond the book itself.
3. Add User Story 2 → test independently → every correction is now visible from the CLI's own
   output, completing SC-001/SC-002.
4. Polish: document the flag, validate the quickstart end to end.
