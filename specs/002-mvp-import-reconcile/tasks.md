# Tasks: MVP Import and Reconcile

**Input**: Design documents from `/specs/002-mvp-import-reconcile/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, quickstart.md

**Organization**: Tasks are grouped by user story so issues 11-15 can be delivered and tested independently.

## Phase 1: Setup

- [X] T001 Verify the worktree, Python 3.12 Poetry environment and clean baseline in `.worktrees/002-mvp-import-reconcile/`
- [X] T002 Settle the dependency manifest per D-001: gnewcash removed from `pyproject.toml`, not forked/patched
- [X] T003 [P] Add synthetic GnuCash fixture generation support in `tests/fixtures/parser_book.py`
- [X] T004 [P] Add synthetic import/export fixtures in `tests/fixtures/`
- [X] T005 [P] Document the selected CLI contract in `specs/002-mvp-import-reconcile/contracts/cli.md`

## Phase 2: Foundational

- [X] T006 Extend shared records with existing split and transaction fields in `src/gnucash_importer/models.py`
- [X] T007 [P] Extend the streaming book reader for transactions and splits in `src/gnucash_importer/book.py`
- [X] T008 [P] Add import and reconcile exit codes and domain errors in `src/gnucash_importer/errors.py`
- [X] T009 [P] Add atomic backup and lock-detection helpers in `src/gnucash_importer/import_write.py`
- [X] T010 [P] Add masked account/online-id formatting helpers in `src/gnucash_importer/summary.py` (`account_label`) and `src/gnucash_importer/cli.py` (`_mask_tail`)
- [X] T011 Extend the CLI parser with `import` and `reconcile` subcommands in `src/gnucash_importer/cli.py`
- [X] T012 Add shared synthetic book and split test helpers in `tests/conftest.py` (`book_path`/`plain_book_path`/`fixtures_dir` fixtures)

**Checkpoint**: Foundation ready; all user stories can proceed independently.

## Phase 3: User Story 1 - Prove the GnuCash write path (Priority: P1)

**Goal**: Add issue 11 prototype proof for plain/gzip GnuCash books and record the implementation decision.

**Independent Test**: Synthetic round-trip tests prove one balanced transaction adds no unrelated data and GnuCash Check & Repair-style invariants pass.

- [X] T013 [P] [US1] Test loading plain books with lots in `tests/test_book.py` (per D-001, reads do not use gnewcash; covered by `test_gzip_and_plain_books_give_the_same_accounts` and `test_an_account_with_lots_keeps_its_own_guid`)
- [X] T014 [P] [US1] Test loading gzip books with lots in `tests/test_book.py` (as T013)
- [X] T015 [P] [US1] Test one balanced transaction round trip in `tests/test_import_write.py`
- [X] T016 [P] [US1] Test that lots, prices and scheduled transactions survive round trips in `tests/test_import_write.py`
- [X] T017 [US1] Implement a prototype writer for a single balanced transaction in `src/gnucash_importer/import_write.py`
- [X] T018 [US1] Record the selected dependency and round-trip decision in `specs/002-mvp-import-reconcile/research.md` (D-001 superseded: minimal writer, gnewcash removed)

**Checkpoint**: User Story 1 is independently validated for plain and gzip synthetic books.

## Phase 4: User Story 2 - Detect existing transactions (Priority: P1)

**Goal**: Extend the reader and report new, duplicate and possible-duplicate rows without modifying the book.

**Independent Test**: Re-importing same or overlapping exports yields no new rows for known matches and keeps repeats count-aware.

- [X] T019 [P] [US2] Test matching `data-model.md` `IncomingRow.bank_id` against `ExistingSplit.online_id` in `tests/test_duplicate.py`
- [X] T020 [P] [US2] Test split-level amount/date/description matching with `data-model.md` `ExistingSplit.account_guid` in `tests/test_duplicate.py`
- [X] T021 [P] [US2] Test count-aware repeat purchases in `tests/test_duplicate.py`
- [X] T022 [P] [US2] Test the three-calendar-day possible-duplicate window in `tests/test_duplicate.py`
- [X] T023 [P] [US2] Test account-number and online-id masking in the `import` preview, in `tests/test_cli.py` (a CLI-output concern, not `duplicate.py`'s own classification)
- [X] T024 [US2] Implement `ExistingSplit` and `ExistingTransaction` reads in `src/gnucash_importer/book.py`
- [X] T025 [US2] Implement `data-model.md` `DuplicateResult.classification` (`NEW`/`DUPLICATE`/`POSSIBLE_DUPLICATE`) and count-aware matching in `src/gnucash_importer/duplicate.py`
- [X] T026 [US2] Integrate duplicate reporting, printing each possible duplicate's source file and line, into `src/gnucash_importer/cli.py`

**Checkpoint**: User Story 2 reports duplicate and possible-duplicate results read-only.

## Phase 5: User Story 3 - Reconcile balances before writing (Priority: P1)

**Goal**: Compare opening and closing book/bank balances and block unsafe apply operations.

**Independent Test**: Agreement, mismatch and unavailable reconciliation are reported per account without modifying the book.

- [X] T027 [P] [US3] Test agreement and exact per-account difference in `tests/test_reconcile.py`
- [X] T028 [P] [US3] Test opening versus closing/preexisting mismatch separation in `tests/test_reconcile.py`
- [X] T029 [P] [US3] Test that post-export transactions do not affect reconciliation in `tests/test_reconcile.py`
- [X] T030 [P] [US3] Test unavailable reconciliation for formats without balance columns in `tests/test_reconcile.py`
- [X] T031 [US3] Implement `data-model.md` `ReconciliationResult` fields, including `ReconciliationResult.status` (`AGREE`/`MISMATCH`/`UNAVAILABLE`), in `src/gnucash_importer/models.py`
- [X] T032 [US3] Implement per-account opening/closing reconciliation in `src/gnucash_importer/reconcile.py`
- [X] T033 [US3] Print per-account reconciliation (agree/mismatch/preexisting-vs-introduced/
  unavailable) in the `import` preview, in `src/gnucash_importer/cli.py`. At this point
  `--apply` itself still returned a clear "not yet implemented" usage error (exit 2); T043
  (US4) later wired the actual exit-4 mismatch gate together with the real write path, so
  `--apply` never silently reports success without writing anything.

**Checkpoint**: User Story 3 provides actionable pre-write reconciliation and exit-code 4 mismatch behavior.

## Phase 6: User Story 4 - Import new transactions safely (Priority: P1)

**Goal**: Add dry-run preview and guarded apply of only accepted new rows.

**Independent Test**: Apply changes the book only for valid new rows, preserves existing transactions, backs up atomically and is idempotent.

- [X] T034 [P] [US4] Test dry-run leaves a plain book unchanged in `tests/test_import_write.py`
- [X] T035 [P] [US4] Test dry-run leaves a gzip book unchanged in `tests/test_import_write.py`
- [X] T036 [P] [US4] Test lock-file refusal and backup creation in `tests/test_import_write.py`
- [X] T037 [P] [US4] Test balanced Imbalance posting and import-batch traceability in `tests/test_import_write.py`
- [X] T038 [P] [US4] Test that `--accept-possible-duplicate SOURCE_FILE:LINE` (`contracts/cli.md`) includes exactly the named row and no other possible duplicate in `tests/test_cli.py` (CLI-dispatch level; `tests/test_import_write.py` covers `apply_batch`'s own `accepted_possible_duplicates` field directly)
- [X] T039 [P] [US4] Test that an `--accept-possible-duplicate` target not matching a possible duplicate from the run exits `2` (`contracts/cli.md`) in `tests/test_cli.py`
- [X] T040 [P] [US4] Test post-write reconciliation and rerun idempotency in `tests/test_import_write.py`
- [X] T041 [US4] Implement `data-model.md` `ImportBatch.accepted_possible_duplicates`, `.transactions` and `.backup_path` fields via `apply_batch` in `src/gnucash_importer/import_write.py`. `WriteDecision`'s fields are evidence of the already-settled D-001 decision, not a runtime object any code constructs; they are recorded in `research.md` instead.
- [X] T042 [US4] Implement backup, lock check and atomic replacement in `src/gnucash_importer/import_write.py` (already proven in US1/T017; this phase adds the direct lock-refusal and backup-uniqueness unit tests at T036)
- [X] T043 [US4] Implement the `import` command, `--apply` flow, and repeatable `--accept-possible-duplicate SOURCE_FILE:LINE` parsing/validation per `contracts/cli.md` in `src/gnucash_importer/cli.py`. Also fixes the AUD-hardcoding risk `research.md` flagged after D-001: the writer now reuses the book's own first transaction currency (`import_write._book_currency`) instead of a fixed value.

**Checkpoint**: User Story 4 completes a safe, repeatable import write.

## Phase 7: User Story 5 - Mark matched splits reconciled (Priority: P2)

**Goal**: Mark only tool-imported matched splits reconciled after exact balance agreement.

**Independent Test**: Reconcile preview/apply changes only reconciled state and reconciled date on tool-imported splits.

- [X] T044 [P] [US5] Test no reconciled marking for mismatched accounts in `tests/test_reconcile.py`
- [X] T045 [P] [US5] Test possible duplicates are never marked reconciled in `tests/test_reconcile.py`
- [X] T046 [P] [US5] Test `data-model.md` `ExistingSplit.reconciled_state` and `ExistingSplit.reconciled_date` updates on matched imported splits in `tests/test_reconcile.py`
- [X] T047 [P] [US5] Test existing hand-entered splits remain unchanged under option B in `tests/test_reconcile.py`
- [X] T048 [US5] Implement reconciliation state/date updates for tool-imported splits in `src/gnucash_importer/import_write.py` (already proven in US1/T017 via `mark_imported_reconciled`; this phase adds candidate selection — `reconcile.tool_imported_matches`, `reconcile.reconciled_balance` — and the end-to-end CLI test in `tests/test_cli.py`)
- [X] T049 [US5] Implement the `reconcile` command and dry-run preview in `src/gnucash_importer/cli.py`

**Checkpoint**: User Story 5 marks only the allowed splits after exact reconciliation.

## Phase 8: Polish & Cross-Cutting Concerns

- [X] T050 [P] Add privacy and full-value masking tests for output and logs in `tests/test_cli.py`
- [X] T051 [P] Update CLI documentation and `README.md` for `import` and `reconcile`
- [X] T052 [P] Verify the feature diagrams in `specs/002-mvp-import-reconcile/diagrams/` still match the implemented behavior
- [X] T053 Run the quickstart scenarios in `specs/002-mvp-import-reconcile/quickstart.md` (rewrote it first: its example commands referenced `tests/fixtures/reconcile-all-accounts.csv`/`reconcile-book.gnucash`, which never existed — this project never commits even synthetic `.gnucash` books as static files, generating them at test/run time instead via `tests/fixtures/parser_book.py`. Every command in the rewritten guide was executed by hand against a scratch book and export; outputs match exactly.)
- [X] T054 Run `bash scripts/pre_commit_checks.sh`
- [X] T055 Run `bash scripts/pre_push_checks.sh`
- [X] T056 Verify no real financial data or secrets are tracked (enforced by `pre_push_checks.sh`, which passed; `git status` shows no new fixture/book files added)

## Dependencies & Execution Order

- **Setup**: T001-T005
- **Foundational**: T006-T012, which block all user stories
- **US1**: T013-T018, independent of US2-US5 after T006-T012
- **US2**: T019-T026, independent of US3-US5
- **US3**: T027-T033, independent of US2 but required before US4 apply
- **US4**: T034-T043, depends on US1-US3
- **US5**: T044-T049, depends on US1-US4
- **Polish**: T050-T056, after all selected stories

## Parallel Opportunities

- T003-T005 can run in parallel.
- T007-T010 can run in parallel after T006.
- All tests in a user-story phase marked `[P]` can run in parallel.
- US1-US3 can proceed in parallel after Foundational; US4 and US5 are sequential gates.

## Implementation Strategy

### MVP First

1. Complete Setup and Foundational.
2. Complete US1 write-path proof.
3. Complete US2 duplicate detection.
4. Complete US3 reconciliation.
5. Complete US4 guarded import.
6. Complete US5 reconciliation marking.

### Incremental Delivery

Each user-story phase ends in an independently testable checkpoint. The first MVP milestone is
the proven write path plus read-only duplicate detection and reconciliation; guarded apply and
post-import reconcile follow only after those gates pass.

## Phase 9: Convergence

- [X] T057 [P] Test the post-write reconciliation-mismatch branch of `_run_import` in
  `tests/test_cli.py`: force the post-write check to disagree with the pre-write check and
  assert exit 4, the "written transactions remain" message, and that the written rows stay
  in the book, per FR-022 (partial)
- [X] T058 [P] Test the CLI-level lock-refusal path for both `import --apply` and
  `reconcile --apply` in `tests/test_cli.py` (a lock file present when each command runs),
  asserting the right message and exit code per FR-017 (partial)
- [X] T059 [P] Test `import_write.py`'s untested negative/edge branches in
  `tests/test_import_write.py`: `find_imbalance_guid`'s missing-Imbalance-account error,
  `_book_currency`'s no-transaction-yet fallback to `DEFAULT_CURRENCY`, and `apply_import`'s
  "not a GnuCash XML book" error and its count-data-absent branch, per FR-016, FR-018, D-001
  (partial)
- [X] T060 [P] Test `_fraction`'s non-`"N/100"` branches in `tests/test_book.py` (a bare
  integer `split:value`) and `tests/test_import_write.py` (an amount needing more than two
  decimal places), per Constitution VII (partial)
- [X] T061 [P] Test `_parse_transaction`/`_parse_split` returning `None` for a malformed
  transaction (missing id or short date) and a malformed split (missing id, account or
  value) in `tests/test_book.py`, per FR-001 (partial)
- [X] T062 [P] Test `_run_reconcile`'s remaining branches in `tests/test_cli.py`: the
  reconciliation-unavailable path through the `reconcile` command, an AGREE account with no
  matched candidates to mark, and the "No splits to mark reconciled." `--apply` message, per
  FR-012, FR-024 (partial)

## Phase 10: Acceptance Verification

- [ ] T063 [P] Perform manual GnuCash validation for issues #11 and #14: open the synthetic
  plain and gzip books after import, run Check & Repair, and confirm no unrelated data changed
  or repair problems, per SC-009 and US1/US4 acceptance.
- [ ] T064 [P] Perform manual GnuCash reconciliation-window validation for issue #15: open a
  synthetic reconciled book and confirm the Reconcile window shows the expected starting
  balance after tool-imported splits are marked, per issue #15 acceptance.
- [X] T065 Add an automated preexisting-mismatch apply test for issue #13: confirm a mismatch
  remains labeled preexisting, `--apply` proceeds when it introduces no additional mismatch,
  and the mismatch does not block the write, per FR-011/D-003.
- [ ] T066 Preserve exact Decimal precision in `import_write._fraction`, rejecting unsupported
  precision or emitting an exact GnuCash fraction rather than truncating values beyond six
  decimal places.
- [ ] T067 Route `BookError` raised by existing-transaction reads through the CLI's DataError
  exit-code 3 handling for both `import` and `reconcile`, rather than allowing a traceback.
