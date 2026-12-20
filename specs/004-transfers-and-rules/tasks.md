# Tasks: Transfer Pairing and Categorisation Rules

**Input**: Design documents from `/specs/004-transfers-and-rules/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, quickstart.md

**Organization**: Tasks are grouped by user story so US1 (transfer pairing, closing #17) and
US2 (categorisation rules, closing #16) can be delivered and tested independently, per
`spec.md`'s Assumptions ("either can be implemented, tested and demonstrated without the
other"). Tests are included per the constitution's Testing Standards (positive and negative
cases per module, core logic developed test-first).

## Phase 1: Setup

No setup tasks: this feature adds no new dependency (the rules file uses stdlib `tomllib`,
already a dependency of `parsers/formats.py`) and no project-wide scaffolding. Each user story
below creates its own new module.

## Phase 2: Foundational

No blocking prerequisites are shared by both stories. `transfer.py` and `rules.py` are
independent, book-free modules touching disjoint parts of `models.py`; the one file both
stories' CLI wiring touches (`cli.py`'s `_run_import`) is additive in a fixed order (pairing
before rules, per `spec.md`'s Assumptions and research.md D-001), so US2 can be built and
tested with no pairing present at all — in that case every `NEW` row is simply "unpaired" and
goes straight to rule matching, exactly as it will once US1 also exists. Proceed directly to
the user story phases.

**Repo-hygiene fix already applied (`/speckit-analyze` finding C1)**: `.gitignore`,
`AGENTS.md`'s Hard rules, and `scripts/pre_push_checks.sh` referred to a `rules.json` file,
but this feature resolved the rules file as TOML (`spec.md` Clarifications, research.md
D-008) — a name that `.gitignore`/the push gate never actually protected. All three were
updated directly (`.gitignore` and `AGENTS.md` now say `rules.toml`; `pre_push_checks.sh`
gained an exact-name check for a tracked `rules.toml`, excluding `tests/fixtures/`) ahead of
any implementation task below, so no code task needs to repeat this.

## Phase 3: User Story 1 - Transfers between my own accounts post as one transaction (Priority: P1) 🎯 MVP

**Goal**: Detect, among this run's `NEW` rows, pairs with exactly opposite amounts in two
different mapped accounts within 3 days of each other, and write each as one transaction with
a real split in each account instead of two `Imbalance` transactions.

**Independent Test**: Import an export with one such pair and confirm the dry run reports one
paired transfer (not two `Imbalance` entries); `--apply` writes exactly one transaction with a
split in each real account (`quickstart.md` Scenario 1). Import a second export where one row
has two equally valid candidates and confirm both are reported ambiguous, neither paired
(`quickstart.md` Scenario 2).

### Tests for User Story 1

- [X] T001 [P] [US1] Test an unambiguous pair — opposite, exactly equal amounts, two different
  mapped accounts, dates 3 days apart — is returned in `TransferPairingResult.pairs`
  (`data-model.md` `TransferPairingResult.pairs`; FR-001, FR-002, SC-001) in
  `tests/test_transfer.py`
- [X] T002 [P] [US1] Test dates exactly 4 days apart never pair, confirming the 3-day boundary
  (`data-model.md` `TransferPairingResult.pairs`; FR-001) in `tests/test_transfer.py`
- [X] T003 [P] [US1] Test amounts off by even one cent never pair — no tolerance
  (`data-model.md` `TransferPair.row_a`/`row_b`; FR-001) in `tests/test_transfer.py`
- [X] T004 [P] [US1] Test two rows in the *same* account never pair, even if otherwise
  opposite and in-window (FR-001) in `tests/test_transfer.py`
- [X] T005 [P] [US1] Test more than one equally valid candidate for the same row puts *all* of
  them in `TransferPairingResult.ambiguous`, none in `.pairs` (`data-model.md`
  `TransferPairingResult.ambiguous`; FR-003, SC-002) in `tests/test_transfer.py`
- [X] T006 [P] [US1] Test count-aware consumption: a row already claimed by one pair is
  unavailable as a candidate for a second row (FR-004) in `tests/test_transfer.py`
- [X] T007 [P] [US1] Test a row with no opposite-amount candidate at all appears in neither
  `.pairs` nor `.ambiguous` (FR-007) in `tests/test_transfer.py`
- [X] T008 [P] [US1] Test `_transfer_transaction_xml` writes one transaction with two
  real-account splits, each carrying its own row's `online_id` slot when that row has a
  `bank_id`, with every other byte of a plain book unchanged, in `tests/test_import_write.py`
- [X] T009 [P] [US1] Test the same round trip on a gzip book in `tests/test_import_write.py`
- [X] T010 [P] [US1] Test the `import` dry-run preview lists every pair (both accounts, dates,
  amount) under "Transfer pairs" and every unresolved row under "Ambiguous transfer
  candidates" (FR-006) in `tests/test_cli.py`
- [X] T011 [P] [US1] Test `--apply` writes exactly one transaction per pair, that a row already
  classified `DUPLICATE` by `duplicate.py` is never offered to pairing — the unit-level half of
  FR-005 (research.md D-001) — and that `ImportBatch.transfer_pairs` names exactly the pairs
  written (`data-model.md` `ImportBatch.transfer_pairs`) in `tests/test_cli.py`
- [X] T012 [P] [US1] Test the full two-run scenario literally named by issue #17's third
  acceptance criterion (FR-005, SC-003): `--apply` writes a transfer pair in one run (two
  real-account splits, each with its row's `online_id`); a second `import` run against a
  later-overlapping export that includes one or both of those same rows again classifies them
  `DUPLICATE` (via `online_id`, per `duplicate.py`, unchanged by this feature) and writes
  nothing further for either leg — confirming "already in book" is never entered again, in
  `tests/test_cli.py`
- [X] T013 [P] [US1] Test an unpaired or ambiguous row still imports to `Imbalance` exactly as
  it would without this feature (FR-007) in `tests/test_cli.py`
- [X] T014 [P] [US1] Test the dry-run preview's "Transfer pairs" and "Ambiguous transfer
  candidates" sections mask account numbers and `online_id` to their last 4 characters, the
  same way every other preview line already does (FR-017) in `tests/test_cli.py`
- [X] T015 [P] [US1] Test a transfer's two legs arriving in two *different export files passed
  to the same `import` run* are still paired (spec.md Edge Cases; distinct from T012's
  two-separate-*runs* case) in `tests/test_cli.py`

### Implementation for User Story 1

- [X] T016 [US1] Add `TransferPair` (`row_a`, `row_b`) and `TransferPairingResult` (`pairs`,
  `ambiguous`) dataclasses, and `ImportBatch.transfer_pairs: tuple[TransferPair, ...] = ()`
  (`data-model.md` `TransferPair.row_a`, `TransferPair.row_b`, `TransferPairingResult.pairs`,
  `TransferPairingResult.ambiguous`, `ImportBatch.transfer_pairs`) in
  `src/gnucash_importer/models.py`
- [X] T017 [US1] Implement `find_transfer_pairs(rows) -> TransferPairingResult` — pure,
  book-free, consuming each row at most once (research.md D-001, D-002; depends on T016) in
  new file `src/gnucash_importer/transfer.py`
- [X] T018 [US1] Implement `_transfer_transaction_xml(row_a, row_b, currency)` in
  `src/gnucash_importer/import_write.py`, reusing `_guid`, `_fraction`, `_xml_escape` and the
  `online_id`-slot logic `_transaction_xml` already has (research.md D-005; depends on T016)
- [X] T019 [US1] Extend `apply_batch`/`apply_import` to also write every `TransferPair` via
  `_transfer_transaction_xml` within the same backup/atomic-replace run, recording them on
  `ImportBatch.transfer_pairs` (`data-model.md` `ImportBatch.transfer_pairs`) in
  `src/gnucash_importer/import_write.py` — depends on T018
- [X] T020 [US1] Wire `find_transfer_pairs()` into `cli.py`'s `_run_import`, run on the `NEW`
  rows `duplicate.py` already classified for this run across every export file given in the
  run (research.md D-001), extend the dry-run preview with "Transfer pairs" / "Ambiguous
  transfer candidates" sections, masked to last 4 characters like every other preview line
  (FR-006, FR-017), and pass the result through to the apply path — depends on T017, T019, in
  `src/gnucash_importer/cli.py`

**Checkpoint**: User Story 1 is independently functional — transfer pairing works end to end;
behaviour for unpaired/ambiguous rows and for rows with no candidate is unchanged.

## Phase 4: User Story 2 - Transactions post to the right account via explicit rules (Priority: P2)

**Goal**: A new, optional `--rules FILE` loads a TOML rules file, validates every rule's
target account against the book up front, and routes every row not claimed by transfer pairing
to the first matching rule's account (case-insensitive substring, file order wins), else
`Imbalance` unchanged.

**Independent Test**: With no transfer pairing present (or with it present but finding nothing
for a given row), create a rules file with one rule matching a transaction's description, run
`import` without `--apply`, and confirm the dry run shows that row routed to the rule's account
with the rule named; a row matching no rule is reported unchanged, going to `Imbalance`
(`quickstart.md` Scenarios 3-5).

### Tests for User Story 2

T021-T036 are independent of US1. The one exception is T037, which needs both this phase's
CLI wiring (T045) and US1's (T020) and so cannot run until both exist — see its own
dependency note below.

- [X] T021 [P] [US2] Test `RulesFile.load()` parses a valid TOML rules file into raw
  pattern/account pairs (research.md D-003; FR-008) in `tests/test_rules.py`
- [X] T022 [P] [US2] Test `RulesFile.load()` on malformed TOML content raises `RulesFileError`
  (FR-015) in `tests/test_rules.py`
- [X] T023 [P] [US2] Test `validate_rules()` resolves every rule's account via
  `BookAccounts.by_full_name()` into `CategoryRule.target_account` when all accounts exist and
  are not placeholders (`data-model.md` `CategoryRule.target_account`; FR-009) in
  `tests/test_rules.py`
- [X] T024 [P] [US2] Test `validate_rules()` raises `RulesFileError` naming the offending rule
  and account for a rule whose account is absent from the book (FR-009, SC-006) in
  `tests/test_rules.py`
- [X] T025 [P] [US2] Test `validate_rules()` raises `RulesFileError` the same way for a rule
  naming a placeholder account (FR-009, SC-006) in `tests/test_rules.py`
- [X] T026 [P] [US2] Test `RuleSet.match()` matches a pattern as a case-insensitive substring
  of the narrative (research.md D-004; `data-model.md` `RuleSet`, `CategoryRule.pattern`;
  FR-008a) in `tests/test_rules.py`
- [X] T027 [P] [US2] Test `RuleSet.match()` returns the first matching rule in file order when
  more than one rule matches the same narrative (FR-008a, FR-011; data-model.md's "file order
  is the sole, explicit tiebreaker") in `tests/test_rules.py`
- [X] T028 [P] [US2] Test `RuleSet.match()` returns `None` when no rule matches (FR-012) in
  `tests/test_rules.py`
- [X] T029 [P] [US2] Test `RulesFileError`'s rendering names the file and the offending rule
  (parallel to `FormatsFileError`) in `tests/test_errors.py`
- [X] T030 [P] [US2] Test the widened `_transaction_xml(row, counter_guid, currency)` writes a
  rule-routed row's second split to the given `counter_guid` (not necessarily Imbalance), with
  every other byte of a plain and a gzip book unchanged, in `tests/test_import_write.py`
- [X] T031 [P] [US2] Test `import` with no `--rules` given behaves exactly as today — every
  unpaired row posts to `Imbalance` (FR-016) in `tests/test_cli.py`
- [X] T032 [P] [US2] Test `--rules PATH` naming a file that does not exist, or that cannot be
  opened, is a usage error (exit `2`), the same way a missing or unopenable `--formats` file is
  today via `_check_paths` — never a `RulesFileError` — in `tests/test_cli.py`
- [X] T033 [P] [US2] Test `--rules FILE` whose path opens but whose content fails to parse, or
  that names a missing or placeholder account, exits `3` with nothing written — even for rows
  that would have matched a *different*, valid rule in the same file (FR-009, FR-015, SC-006)
  in `tests/test_cli.py`
- [X] T034 [P] [US2] Test a valid rule routes its matching row to the rule's account, the
  dry-run preview names the matching rule (FR-010, FR-013, SC-004), and
  `ImportBatch.categorisations` records the outcome (`data-model.md`
  `CategorisationOutcome.row`, `CategorisationOutcome.matched_rule`,
  `CategorisationOutcome.target_account_guid`, `ImportBatch.categorisations`) in
  `tests/test_cli.py`
- [X] T035 [P] [US2] Test the import summary reports the count of rows that matched no rule and
  no transfer pair (FR-014, SC-005) in `tests/test_cli.py`
- [X] T036 [P] [US2] Test a rule-routed row's preview and summary lines mask account numbers to
  their last 4 characters, the same way every other preview/summary line already does (FR-017)
  in `tests/test_cli.py`
- [X] T037 [US2] Test priority when a row matches *both* an unambiguous transfer-pair candidate
  and a rule's pattern: the row is paired, never rule-routed (spec.md Edge Cases) — depends on
  both T020 (US1's pairing wired into `_run_import`) and T045 (US2's rule matching wired into
  `_run_import`), so this task can only run once both stories' CLI wiring exists, in
  `tests/test_cli.py`

### Implementation for User Story 2

- [X] T038 [US2] Add `RulesFileError(DataError)`, parallel to `FormatsFileError`, in
  `src/gnucash_importer/errors.py`
- [X] T039 [US2] Add `CategoryRule` (`pattern`, `target_account`), `CategorisationOutcome`
  (`row`, `matched_rule`, `target_account_guid`), and `ImportBatch.categorisations:
  tuple[CategorisationOutcome, ...] = ()` (`data-model.md` `CategoryRule.pattern`,
  `CategoryRule.target_account`, `CategorisationOutcome.row`,
  `CategorisationOutcome.matched_rule`, `CategorisationOutcome.target_account_guid`,
  `ImportBatch.categorisations`) in `src/gnucash_importer/models.py`
- [X] T040 [US2] Implement `RulesFile.load(path)` — TOML parse plus structural validation only
  (unknown keys, a missing `pattern` or `account`), mirroring `parsers/formats.py`'s
  `_FormatsFile` (research.md D-003; FR-008; depends on T038) in new file
  `src/gnucash_importer/rules.py`
- [X] T041 [US2] Implement `validate_rules(raw_rules, accounts: BookAccounts) ->
  tuple[CategoryRule, ...]`, resolving each account via `BookAccounts.by_full_name()` and
  raising `RulesFileError` for a missing or placeholder target (`data-model.md`
  `CategoryRule.target_account`; FR-009; depends on T039, T040) in
  `src/gnucash_importer/rules.py`
- [X] T042 [US2] Implement `RuleSet` — construct it from `validate_rules()`'s
  `tuple[CategoryRule, ...]` (`data-model.md` `RuleSet.rules`) and implement
  `RuleSet.match(narrative) -> CategoryRule | None`, case-insensitive substring, first match in
  file order wins (research.md D-004; FR-008a; depends on T041) in
  `src/gnucash_importer/rules.py`
- [X] T043 [US2] Widen `_transaction_xml`'s `imbalance_guid` parameter to `counter_guid` in
  `src/gnucash_importer/import_write.py` — no dependency on T016-T020 (a different function in
  the same file); if US1 is developed in parallel, rebase against whichever of T018/T019 lands
  first rather than sequencing one after the other
- [X] T044 [US2] Add the `--rules FILE` option to the argument parser; when given, check the
  path exists and opens the same way `--formats` is checked (usage error, exit `2`, otherwise),
  then load and validate the rules file before any row is categorised (FR-009), treating a
  parse or validation failure as `RulesFileError` (exit `3`) — depends on T041, in
  `src/gnucash_importer/cli.py`
- [X] T045 [US2] In `_run_import`, apply `RuleSet.match()` to every row transfer pairing left
  unpaired (or every `NEW` row, if US1 is not yet present), build `CategorisationOutcome` for
  each, extend the dry-run preview to name each matched rule and account and the summary with
  the uncategorised count, both masked to last 4 characters like every other line (FR-013,
  FR-014, FR-017), and record the outcomes on `ImportBatch.categorisations` (`data-model.md`
  `ImportBatch.categorisations`) — depends on T042, T043, in `src/gnucash_importer/cli.py`
- [X] T046 [US2] Extend `apply_batch`/`apply_import` to write each non-paired row via the
  widened `_transaction_xml` using its `CategorisationOutcome.target_account_guid` (Imbalance
  when `matched_rule` is `None`) — depends on T043, T045, in
  `src/gnucash_importer/import_write.py`

**Checkpoint**: User Stories 1 and 2 both work independently and together — a row can be
claimed by a transfer pair, routed by a rule, or fall through to `Imbalance`, in that order.

## Phase 5: Polish & Cross-Cutting Concerns

- [X] T047 [P] Run `quickstart.md`'s five scenarios end to end against a real scratch book and
  confirm every "Expected" outcome, including the exit codes in `contracts/cli.md`
- [X] T048 [P] Update `README.md`'s command reference and `wiki/overview.md` /
  `wiki/architecture.md` (via the `docs-uplift` agent or by hand) to document `--rules` and
  transfer pairing, per the constitution's Documentation quality gate
- [X] T049 Confirm `pytest --cov` stays at or above the 80% gate for the two new modules
  (`transfer.py`, `rules.py`) and the touched functions in `import_write.py`/`cli.py`
- [X] T050 [P] Add direct unit tests for the plain dataclasses added by this feature —
  `TransferPair`, `TransferPairingResult`, `CategoryRule`, `CategorisationOutcome`, and
  `ImportBatch`'s new `transfer_pairs`/`categorisations` fields (`data-model.md`) — construction
  and field access only, since their behaviour is already covered via `test_transfer.py`/
  `test_rules.py`/`test_cli.py` — depends on T016, T039, in `tests/test_models.py`

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup / Foundational**: No tasks (the `.gitignore`/`AGENTS.md`/`pre_push_checks.sh` fix
  noted in Phase 2 is already applied); both user story phases can start immediately.
- **User Story 1 (Phase 3)**: No dependency on User Story 2.
- **User Story 2 (Phase 4)**: No dependency on User Story 1's code existing for its own
  implementation (T045's fallback covers that case) — except T037, a cross-story integration
  test that explicitly needs both T020 and T045 to exist, and so cannot run until both stories'
  CLI wiring is in place. T043 (widening `_transaction_xml`) has no code dependency on T018/T019
  (a different function in the same file); if both stories are developed in parallel, rebase
  one onto the other before merging rather than sequencing them.
- **Polish (Phase 5)**: Depends on whichever of Phase 3 / Phase 4 has been completed; T047
  needs both for the full five-scenario walkthrough; T037 (above) also needs both.

### Within Each User Story

- Tests (T001-T015 for US1; T021-T037 for US2) are written first and must fail before their
  matching implementation task.
- Models before the module that uses them (T016 before T017; T039 before T040/T041).
- Module logic before CLI wiring (T017/T019 before T020; T040/T041/T042/T043 before
  T044/T045/T046).

### Parallel Opportunities

- All of T001-T015 (US1 tests, except T037 which lives in US2's section but needs both
  stories' wiring) can run in parallel with each other; so can T021-T036 (US2 tests) —
  different assertions, same handful of files, but each test is independent of the others.
- T016-T020 (US1 implementation) and T038-T046 (US2 implementation) can proceed in parallel on
  separate branches if staffed, merging before Phase 5, since both touch `models.py` (disjoint
  new fields) and `import_write.py` (US2's T043 widens a parameter US1's T018/T019 do not use)
  — resolve by rebasing one onto the other before merge, not by serialising development.
- T047, T048 and T050 in Phase 5 can run in parallel; T049 should run last, after all three.

---

## Parallel Example: User Story 1

```bash
# Launch all tests for User Story 1 together:
Task: "Test an unambiguous pair in tests/test_transfer.py" (T001)
Task: "Test the 3-day boundary in tests/test_transfer.py" (T002)
Task: "Test no amount tolerance in tests/test_transfer.py" (T003)
Task: "Test same-account rows never pair in tests/test_transfer.py" (T004)
Task: "Test ambiguous candidates in tests/test_transfer.py" (T005)
Task: "Test count-aware consumption in tests/test_transfer.py" (T006)
Task: "Test no-candidate rows in tests/test_transfer.py" (T007)
```

## Parallel Example: User Story 2

```bash
# Launch all RulesFile/RuleSet tests together:
Task: "Test RulesFile.load() on valid TOML in tests/test_rules.py" (T021)
Task: "Test RulesFile.load() on malformed TOML in tests/test_rules.py" (T022)
Task: "Test validate_rules() resolves accounts in tests/test_rules.py" (T023)
Task: "Test validate_rules() rejects a missing account in tests/test_rules.py" (T024)
Task: "Test validate_rules() rejects a placeholder account in tests/test_rules.py" (T025)
Task: "Test RuleSet.match() substring matching in tests/test_rules.py" (T026)
Task: "Test RuleSet.match() file-order tiebreak in tests/test_rules.py" (T027)
Task: "Test RuleSet.match() with no match in tests/test_rules.py" (T028)
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 3 (User Story 1): transfer pairing.
2. **STOP and VALIDATE**: run `quickstart.md` Scenarios 1 and 2 independently.
3. Deploy/demo if ready — closes `#17` on its own.

### Incremental Delivery

1. Add User Story 1 → test independently → deploy/demo (MVP, closes `#17`).
2. Add User Story 2 → test independently → deploy/demo (closes `#16`).
3. Each story adds value without breaking the other; together they close both issues this
   feature was created for. Once both are in, add T037 to confirm the priority order between
   them.

### Parallel Team Strategy

With two developers: one takes Phase 3 (US1), the other Phase 4 (US2) except T037, in parallel
from the start (no foundational phase blocks either) — merge before Phase 5, resolving T043's
`_transaction_xml` parameter widening against whichever of T018/T019 landed first, then add
T037 once both are merged.

---

## Notes

- [P] tasks touch different files, or the same test file with fully independent assertions.
- [Story] label maps task to US1 or US2 for traceability back to `#17` / `#16`.
- Every constrained field in `data-model.md` is cited by at least one *implementing* task
  (test-only citations don't count toward this list, even where they also appear):
  `TransferPair.row_a`/`row_b` (T016), `TransferPairingResult.pairs`/`ambiguous` (T016),
  `ImportBatch.transfer_pairs` (T016, T019, T020), `CategoryRule.pattern`/`target_account`
  (T039, T041), `RuleSet.rules` (T042), `CategorisationOutcome.row`/`matched_rule`/
  `target_account_guid` (T039), `ImportBatch.categorisations` (T039, T045).
- Every FR-/SC- ID in `spec.md`, including FR-005, FR-008, FR-008a and FR-017 and all of
  SC-001 through SC-006, is cited by at least one task above.
- Commit after each task or logical group; stop at either checkpoint to validate independently.
- Avoid: vague tasks, same-file conflicts within one story, cross-story dependencies that break
  independent testability (T037 is the one deliberate exception, and is explicit about it).
