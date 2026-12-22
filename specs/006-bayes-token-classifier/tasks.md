# Tasks: Combined-Evidence Bayesian Categorisation

**Input**: Design documents from `/specs/006-bayes-token-classifier/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/cli.md, quickstart.md

**Organization**: Tasks are grouped by user story. US1 and US2 share one underlying engine
(`bayes_classifier.classify()`): US1's "clear leader" acceptance scenarios and US2's "never
guess" acceptance scenarios are the same function's positive and negative branches (spec.md
User Story 2's own framing: "the safety property the whole feature exists to guarantee"). US1
therefore builds the engine and the `import` wiring; US2 adds the negative-branch test
coverage that proves the safety property, with no new production code of its own. US3
(`bayes-accuracy`) is independent of both and can be built in parallel. Tests are included per
the constitution's Testing Standards (positive and negative cases per module, core logic
developed test-first).

## Phase 1: Setup

No setup tasks: this feature adds no new third-party dependency (stdlib `datetime` only,
already used throughout `book.py`/`models.py`) and no project-wide scaffolding.

## Phase 2: Foundational

No blocking prerequisites shared by all three stories beyond extracting the cleanup logic,
which only US1 and US3 need (US2 adds no production code at all). Proceed directly to US1.

## Phase 3: User Story 1 - Rows with no explicit rule still get categorised correctly (Priority: P1) 🎯 MVP

**Goal**: For a row no `--rules` entry matched, clean the book's own Bayesian history
in-memory, score every candidate account by combining every surviving token's evidence, and
categorise the row when one account leads by the defined margin *and* at least two distinct
tokens agree — otherwise behave exactly as today.

**Independent Test**: `quickstart.md` Scenario 1 (two agreeing tokens categorise a row) and
Scenario 3's opt-out half (`--no-bayes-categorisation` reproduces today's behaviour exactly).

### Tests for User Story 1

- [X] T001 [P] [US1] Test `bayes_cleanup.clean()` drops an amount-like token (e.g. `"$5.00"`)
  (FR-003) in `tests/test_bayes_cleanup.py`
- [X] T002 [P] [US1] Test `bayes_cleanup.clean()` drops a numeric/id-like token (e.g.
  `"000-111"`) (FR-003) in `tests/test_bayes_cleanup.py`
- [X] T003 [P] [US1] Test `bayes_cleanup.clean()` drops a too-short token (FR-003) in
  `tests/test_bayes_cleanup.py`
- [X] T004 [P] [US1] Test `bayes_cleanup.clean()` drops a token whose only target is a deleted
  or placeholder account (FR-003) in `tests/test_bayes_cleanup.py`
- [X] T005 [P] [US1] Test `bayes_cleanup.clean()` drops a token seen only once (FR-003) in
  `tests/test_bayes_cleanup.py`
- [X] T006 [P] [US1] Test `bayes_cleanup.clean()` drops a token last seen in the existing
  transaction register more than 24 months before `as_of` (research.md D-005; FR-003) in
  `tests/test_bayes_cleanup.py`
- [X] T007 [P] [US1] Test `bayes_cleanup.clean()` drops a token with a real historical count
  that matches no existing transaction's description at all ("orphaned", research.md D-001;
  FR-003) in `tests/test_bayes_cleanup.py`
- [X] T008 [P] [US1] Test `bayes_cleanup.clean()` merges counts for the same token across two
  different bank accounts' own Bayesian data before cleaning (research.md D-001, reusing
  `suggest_rules._merge_tokens`'s existing behaviour) in `tests/test_bayes_cleanup.py`
- [X] T009 [P] [US1] Test `bayes_classifier.score_candidates()` sums the counts of every
  cleaned token found as a substring of the narrative, case-insensitive, across *all* of them
  — not just the first match (research.md D-003; FR-002) in `tests/test_bayes_classifier.py`
- [X] T010 [P] [US1] Test `bayes_classifier.classify()` returns a `BayesMatch`
  (`data-model.md` `BayesMatch.target_account`, `.score`, `.runner_up_score`) when one account's
  score is at least double the next-best candidate's and at least two distinct tokens
  contributed to it (research.md D-004; FR-004) in `tests/test_bayes_classifier.py`
- [X] T011 [P] [US1] Test `bayes_classifier.classify()` reports `runner_up_score` as `0` when
  only one candidate account has any evidence at all (`data-model.md`
  `BayesMatch.runner_up_score`) in `tests/test_bayes_classifier.py`
- [X] T012 [US1] Test `_categorise()` calls `bayes_classifier.classify()` only for a row
  `rule_set.match()` already returned `None` for, never for a row an explicit rule matched
  (FR-001, FR-006) in `tests/test_cli.py`
- [X] T013 [US1] Test the `import` dry-run preview's new "Bayes matches (book's own learned
  history):" section names the row, the chosen account and the margin (e.g. "leads 42 to 3"),
  visibly separate from "Rule matches:" and from the uncategorised count (FR-007, SC-003) in
  `tests/test_cli.py`
- [X] T014 [US1] Test `--apply` writes a bayes-categorised row exactly like a rule-routed row
  (one real account, one balancing split, built by the existing `_transaction_xml`), with
  every other byte of a plain book unchanged (FR-012) in `tests/test_import_write.py`
- [X] T015 [US1] Test the same round trip on a gzip book in `tests/test_import_write.py`
- [X] T016 [US1] Test `--no-bayes-categorisation` reproduces, row for row, exactly the
  categorisation outcomes `import` produced before this feature (no bayes match attempted at
  all, even where one would otherwise have been found) (FR-008, SC-004) in `tests/test_cli.py`

### Implementation for User Story 1

- [X] T017 [US1] Create `src/gnucash_importer/bayes_cleanup.py` with
  `clean(bayes, accounts, existing, as_of) -> dict[str, dict[str, int]]`: merge tokens across
  bank accounts (reusing/relocating `suggest_rules._merge_tokens`), then apply all seven
  criteria (amount-like, numeric/id-like, too-short, dead-account, seen-once, stale-for-24-
  months, orphaned-from-registers) (research.md D-001; FR-003) — depends on T001-T008 existing
  as failing tests
- [X] T018 [US1] Add `BayesMatch` dataclass (`data-model.md` `BayesMatch.target_account`,
  `.score`, `.runner_up_score`) to `src/gnucash_importer/models.py`
- [X] T019 [US1] Create `src/gnucash_importer/bayes_classifier.py` with
  `score_candidates(narrative, cleaned) -> dict[str, int]` and
  `classify(narrative, cleaned, accounts) -> BayesMatch | None` applying research.md D-003's
  additive scoring and D-004's four-condition margin rule (margin ratio 2.0, minimum 2
  distinct contributing tokens, minimum winning score 2) (FR-002, FR-004, FR-005) — document
  the three margin constants and their rationale in the module's docstring, satisfying FR-004's
  "the margin MUST be documented" (`/speckit-analyze` finding F4) — depends on T009-T011, T017,
  T018
- [X] T020 [US1] Add `CategorisationOutcome.bayes_match: BayesMatch | None = None`
  (`data-model.md` `CategorisationOutcome.bayes_match`) in `src/gnucash_importer/models.py` —
  depends on T018
- [X] T021 [US1] Add `--no-bayes-categorisation` flag (`store_true`) to the `import` subparser
  in `src/gnucash_importer/cli.py` (research.md D-009; contracts/cli.md)
- [X] T022 [US1] Extend `_categorise()` in `src/gnucash_importer/cli.py`: when
  `rule_set.match()` returns `None` and the opt-out flag is absent, clean the book's bayes data
  once per run via `bayes_cleanup.clean(..., as_of=date.today())` (research.md D-005) and call
  `bayes_classifier.classify()`; set `target_account_guid` from the result when present, else
  fall through to `ImbalanceGuids` exactly as today (FR-001, FR-005, FR-006, FR-008) — depends
  on T019, T020, T021
- [X] T023 [US1] Extend `print_categorisation_preview()` in `src/gnucash_importer/cli.py` with
  a "Bayes matches (book's own learned history):" section, reading `outcome.bayes_match` for
  every outcome not already a rule match (FR-007) — depends on T020, T022

**Checkpoint**: User Story 1 is independently functional — `quickstart.md` Scenario 1 and the
opt-out half of Scenario 3 both pass.

## Phase 4: User Story 2 - Ambiguous or weak evidence never produces a guess (Priority: P1)

**Goal**: Prove the safety property `classify()` already guarantees by construction (Phase 3):
a tied, weak, or single-token-only result never auto-categorises a row.

**Independent Test**: `quickstart.md` Scenario 2 (a single agreeing token is not enough) and
the ambiguous half of Scenario 3 (an ambiguous/dead-account token contributes nothing).

### Tests for User Story 2

No production code: every case below is a negative branch of `classify()` (T019) and
`_categorise()` (T022), already built in Phase 3. These tasks only add the test coverage
`spec.md`'s own User Story 2 asks for.

- [X] T024 [P] [US2] Test `bayes_classifier.classify()` returns `None` when the two best-
  scoring candidates are within the margin of each other (FR-005; spec.md Acceptance Scenario
  US2.1) in `tests/test_bayes_classifier.py`
- [X] T025 [P] [US2] Test `bayes_classifier.classify()` returns `None` when only one token
  survives cleaning for an otherwise-unambiguous account — the exact single-token failure mode
  that caused the earlier revert (research.md D-004; FR-005) in `tests/test_bayes_classifier.py`
- [X] T026 [P] [US2] Test `bayes_classifier.classify()` returns `None` when a row's narrative
  contains no surviving token at all (FR-005; spec.md Acceptance Scenario US2.2) in
  `tests/test_bayes_classifier.py`
- [X] T027 [P] [US2] Test `bayes_classifier.classify()` returns `None` when the winning score
  is below the absolute floor even though its ratio to the runner-up would otherwise qualify
  (research.md D-004) in `tests/test_bayes_classifier.py`
- [X] T028 [US2] Test `_categorise()` posts a row to its currency's `Imbalance` account,
  unchanged, whenever `classify()` returns `None` for any of the above reasons (FR-005) in
  `tests/test_cli.py`; include one `import`-dry-run-level case against a fixture with several
  borderline (tied-score) rows asserting none of them is auto-categorised (SC-002's own
  end-to-end assertion, not just `classify()`'s unit-level conditions — `/speckit-analyze`
  finding F5)

**Checkpoint**: User Story 2's safety property is proven by tests; no behaviour changed from
Phase 3.

## Phase 5: User Story 3 - A user can check how trustworthy this is before relying on it (Priority: P2)

**Goal**: A new, read-only `bayes-accuracy --book BOOK` command reports a real correct/
incorrect rate against the book's own already-categorised transaction history, using
leave-one-out evidence exclusion so a transaction's own outcome never inflates its own score.

**Independent Test**: `quickstart.md` Scenario 4 — against a small synthetic fixture, the
command reports "too little history" rather than a misleadingly precise rate.

### Tests for User Story 3

- [X] T029 [P] [US3] Test the leave-one-out adjustment: for a historical transaction whose own
  narrative contains a cleaned token also pointing at its own actual target account, that
  token's count against that account is decremented by exactly 1 before scoring and restored
  afterward (research.md D-008; FR-010) in `tests/test_bayes_accuracy.py` — the adjustment is
  private to `bayes_accuracy.py` (`data-model.md`'s module boundary table), not a
  `bayes_classifier.py` function, so its test belongs alongside T030-T032, not in
  `tests/test_bayes_classifier.py` (`/speckit-analyze` finding F8)
- [X] T030 [P] [US3] Test a transaction originally posted to a real (non-Imbalance) account is
  scored `outcome == "correct"` when `classify()` (with leave-one-out history) proposes that
  same account, `outcome == "wrong"` when it proposes a different account, and
  `outcome == "declined"` when it proposes nothing — three distinct outcomes, never collapsing
  "declined" into "wrong" (`data-model.md` `RetrospectiveOutcome.actual_account_guid`,
  `.proposed`, `.outcome`; FR-009, `/speckit-analyze` finding F2) in
  `tests/test_bayes_accuracy.py`
- [X] T031 [P] [US3] Test a transaction originally posted to Imbalance (`actual_account_guid`
  is `None`) is scored `outcome == "wrong"` whenever `classify()` proposes any real account for
  it (FR-013), and `outcome == "not_comparable"` when `classify()` proposes nothing
  (`data-model.md` `RetrospectiveOutcome.outcome`, `RetrospectiveReport.not_comparable_count`)
  in `tests/test_bayes_accuracy.py`
- [X] T031a [P] [US3] Test `RetrospectiveReport.attempted_count` equals
  `correct_count + wrong_count`, and that `declined_count` is never included in either
  `attempted_count` or `wrong_count` — the two fractions FR-009 asks for
  (`attempted_count / evaluated_count`, then `correct_count / attempted_count`) are computable
  directly from these fields (`data-model.md` `RetrospectiveReport.attempted_count`,
  `.correct_count`, `.wrong_count`, `.declined_count`; FR-009, `/speckit-analyze` finding F2)
  in `tests/test_bayes_accuracy.py`
- [X] T032 [P] [US3] Test `RetrospectiveReport.too_little_history` is `True` when
  `evaluated_count` is below 100, and the command's output states this explicitly rather than
  presenting a rate (`data-model.md` `RetrospectiveReport.too_little_history`,
  `.evaluated_count`; FR-011, SC-001) in `tests/test_bayes_accuracy.py`
- [X] T033 [US3] Test the `bayes-accuracy` command never writes to the book and never accepts
  `--apply` (contracts/cli.md) in `tests/test_cli.py`

### Implementation for User Story 3

- [X] T034 [US3] Add `RetrospectiveOutcome` (`data-model.md` `.transaction`,
  `.actual_account_guid`, `.proposed`, `.outcome`) and `RetrospectiveReport` (`.outcomes`,
  `.evaluated_count`, `.attempted_count`, `.correct_count`, `.wrong_count`,
  `.declined_count`, `.not_comparable_count`, `.too_little_history`) dataclasses to
  `src/gnucash_importer/models.py` — the four-way `outcome` field (not a bare `bool | None`)
  is the `/speckit-analyze` F2 fix: it keeps a safe decline distinct from a wrong guess —
  depends on T018
- [X] T035 [US3] Create `src/gnucash_importer/bayes_accuracy.py` as its own module (not folded
  into `cli.py` — `/speckit-analyze` finding F1) with `evaluate(book: Path) ->
  RetrospectiveReport`: load existing transactions and cleaned bayes history, apply
  leave-one-out per transaction (research.md D-008), classify each into one of the four
  `outcome` values, and roll up into a `RetrospectiveReport` (FR-009..FR-011, FR-013) —
  depends on T019, T029-T032, T034
- [X] T036 [US3] Add the `bayes-accuracy` subcommand (`--book` only) to
  `src/gnucash_importer/cli.py`, rendering `RetrospectiveReport` per contracts/cli.md's output
  format — depends on T035

**Checkpoint**: User Story 3 is independently functional; `quickstart.md` Scenario 4 passes.

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T037 [P] Refactor `src/gnucash_importer/suggest_rules.py` to call
  `bayes_cleanup.clean()` instead of its own `_is_noise()`/`_resolve_targets()`, so
  `suggest-rules` gains the two recency criteria it never had (research.md D-001) — depends on
  T017
- [X] T038 [P] Update `tests/test_suggest_rules.py` to confirm `suggest-rules` still produces
  identical suggestions on the existing fixture after the refactor, plus new cases for the two
  recency criteria it previously could not exercise — depends on T037
- [X] T039 [P] Extend `tests/fixtures/parser_book.py`'s `_BAYES_MAP` with a second token
  agreeing with `COFFEE` on `Assets:Bank:Spare` (quickstart.md Scenario 1) and enough existing-
  transaction history to exercise `bayes-accuracy`'s 100-transaction floor (T032) — depends on
  nothing, but T009-T016 and T029-T032 depend on this fixture existing
- [X] T040 [P] Update `README.md`'s `import` synopsis with `--no-bayes-categorisation`, the
  `bayes-accuracy` command, and a short explanation of the default-on behaviour — depends on
  T021, T036
- [X] T041a Test SC-005 end to end on one fixture: run `import` on an identical export twice,
  once with `--no-bayes-categorisation` and once without, and assert (a) the uncategorised/
  Imbalance count is lower with the method enabled, and (b) a `bayes-accuracy` run against the
  same fixture's resulting book reports zero `wrong_count` for the rows this method did
  categorise (spec.md SC-005; `/speckit-analyze` finding F3) in `tests/test_cli.py` — depends
  on T022, T035, T039
- [X] T041 Run the full gate (`bash scripts/pre_commit_checks.sh`, then
  `bash scripts/pre_push_checks.sh`) and fix anything it surfaces — depends on every task above,
  including T041a

## Phase 7: Convergence

- [X] T042 Extend `tests/fixtures/parser_book.py`'s shared `_BAYES_MAP` with a second token
  agreeing with `COFFEE` on `Assets:Bank:Spare`, plus the recent existing-transaction history
  `bayes_cleanup.clean()`'s orphan/staleness criteria require for both tokens to survive, so
  `quickstart.md`'s Scenario 1 command works verbatim against the committed fixture — without
  breaking `tests/test_book.py`'s `len(transactions) == 1` assertion or any balance/
  reconciliation assertion elsewhere that depends on the account's current opening balance;
  triage and update every affected test per T039, quickstart.md Scenario 1 (missing)
- [X] T043 Reformat `_print_bayes_accuracy()` in `src/gnucash_importer/cli.py` to report
  `Attempted`, `Correct` and `Wrong` as explicit fraction strings (e.g. `Attempted: 12
  (12/50)`, `Correct: 10 (10/12 of attempted)`) and add the `Declined`/`Not comparable`
  explanatory text, matching contracts/cli.md's `bayes-accuracy` output template; update
  `tests/test_cli.py`'s `bayes-accuracy` assertions accordingly per FR-009, contracts/cli.md
  (partial)
- [X] T044 Align `print_categorisation_preview()`'s Bayes-match section in
  `src/gnucash_importer/cli.py` with contracts/cli.md and quickstart.md's exact wording: header
  `"Bayes matches (book's own learned history):"` and the margin phrased as `"leads <score> to
  <runner_up_score>"` rather than `"(score X vs Y)"`; update every `tests/test_cli.py`
  assertion that checks this section's text per FR-007, contracts/cli.md, quickstart.md
  Scenario 1 (partial)

## Phase 8: Convergence

- [X] T045 Add a per-account breakdown of `"wrong"` outcomes to `bayes-accuracy`'s report:
  group `RetrospectiveReport.outcomes` where `outcome == "wrong"` by `actual_account_guid`
  (the account the user actually chose) and print each account's name and wrong-count so a
  user can tell which accounts or description patterns this method is least trustworthy for,
  per the Key Entities' "Retrospective accuracy report... breakdown of where it disagreed"
  and US3 Acceptance Scenario 2's "which accounts or description patterns are most often
  wrong"; extend `_print_bayes_accuracy()` in `src/gnucash_importer/cli.py`, update
  contracts/cli.md's output template to match, and add a `tests/test_cli.py` case with two
  or more wrong outcomes against different accounts asserting each account's name and count
  appear per US3/AC2 (missing)

---

## Dependencies & Execution Order

- Phase 3 (US1) has no dependency on Phase 4 or 5.
- Phase 4 (US2) depends entirely on Phase 3's `classify()`/`_categorise()` (T019, T022) already
  existing — it adds tests only, no new production code.
- Phase 5 (US3) depends on Phase 3's `bayes_cleanup.clean()` and `bayes_classifier.classify()`
  (T017, T019) but not on Phase 4; it can be built in parallel with Phase 4.
- Phase 6 depends on whichever of T017/T021/T035/T036/T039 each polish task touches; T041a
  depends on T022, T035 and T039 together (it exercises `import` and `bayes-accuracy` on the
  same fixture).

### Parallel Opportunities

- T001-T011 (US1 tests) can all run in parallel with each other — different assertions against
  not-yet-written modules.
- T024-T027 (US2 tests) and T029-T032/T031a (US3 tests) can run in parallel with each other and
  with Phase 3's later tasks once T017-T020 exist, since they only exercise `classify()`'s
  already-built negative branches and `bayes_accuracy.py`'s not-yet-written `evaluate()`
  respectively.
- T037, T038, T039 and T040 in Phase 6 can run in parallel; T041a and T041 run last, in that
  order, after everything else.

---

## Parallel Example: User Story 1

```bash
# Launch all bayes_cleanup tests together:
Task: "Test amount-like token dropped in tests/test_bayes_cleanup.py" (T001)
Task: "Test numeric/id-like token dropped in tests/test_bayes_cleanup.py" (T002)
Task: "Test too-short token dropped in tests/test_bayes_cleanup.py" (T003)
Task: "Test dead-account token dropped in tests/test_bayes_cleanup.py" (T004)
Task: "Test seen-once token dropped in tests/test_bayes_cleanup.py" (T005)
Task: "Test stale-24-months token dropped in tests/test_bayes_cleanup.py" (T006)
Task: "Test orphaned-from-registers token dropped in tests/test_bayes_cleanup.py" (T007)
Task: "Test cross-account token merge in tests/test_bayes_cleanup.py" (T008)
```

## Parallel Example: User Story 2 and 3 together

```bash
# Launch every negative-branch and accuracy test together (both depend only on Phase 3):
Task: "Test tied scores return None in tests/test_bayes_classifier.py" (T024)
Task: "Test single-token-only returns None in tests/test_bayes_classifier.py" (T025)
Task: "Test no surviving token returns None in tests/test_bayes_classifier.py" (T026)
Task: "Test below-floor score returns None in tests/test_bayes_classifier.py" (T027)
Task: "Test leave-one-out adjustment in tests/test_bayes_accuracy.py" (T029)
Task: "Test correct/wrong/declined outcomes in tests/test_bayes_accuracy.py" (T030)
Task: "Test Imbalance-originated handling in tests/test_bayes_accuracy.py" (T031)
Task: "Test attempted/correct/wrong/declined counts add up in tests/test_bayes_accuracy.py" (T031a)
Task: "Test too-little-history flag in tests/test_bayes_accuracy.py" (T032)
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 3 (User Story 1): the scoring engine, the margin rule, and `import` wiring.
2. **STOP and VALIDATE**: run `quickstart.md` Scenario 1 and the opt-out half of Scenario 3.
3. This alone is the entire feature's value proposition and is safe on its own — Phase 4 adds
   no behaviour, only proof.

### Incremental Delivery

1. Add User Story 1 → validate → this is already deployable (MVP).
2. Add User Story 2 → the safety property is now proven by tests, not just by construction.
3. Add User Story 3 → users can now measure real accuracy before relying on the default-on
   behaviour, closing the exact gap ("unambiguous in training data" was not enough) that sank
   the earlier attempt.
4. Phase 6 removes the duplication this feature would otherwise leave behind in
   `suggest_rules.py`.

### Parallel Team Strategy

With two developers: one takes Phase 3 (US1) first since Phase 4 and 5 both depend on its
output; once T017-T020 land, the second developer can start Phase 5 (US3, independent of
Phase 4) while the first continues into Phase 4 (US2, pure test coverage) and Phase 6.

---

## Notes

- [P] tasks touch different files, or the same test file with fully independent assertions.
- [Story] label maps task to US1, US2 or US3 for traceability back to `spec.md`.
- Every constrained field in `data-model.md` is cited by at least one *implementing* task
  (test-only citations don't count toward this list, even where they also appear):
  `BayesMatch.target_account`/`.score`/`.runner_up_score` (T018), `CategorisationOutcome.bayes_match`
  (T020), `RetrospectiveOutcome.transaction`/`.actual_account_guid`/`.proposed`/`.outcome`
  (T034), `RetrospectiveReport.outcomes`/`.evaluated_count`/`.attempted_count`/
  `.correct_count`/`.wrong_count`/`.declined_count`/`.not_comparable_count`/
  `.too_little_history` (T034).
- Every FR-/SC- ID in `spec.md`, FR-001 through FR-013 and SC-001 through SC-005, is cited by
  at least one task above (SC-005 by T041a, added in the `/speckit-analyze` remediation pass —
  finding F3).
- Commit after each task or logical group; stop at either checkpoint to validate independently.
- Avoid: vague tasks, same-file conflicts within one story, cross-story dependencies that break
  independent testability (Phase 4 and 5's shared dependence on Phase 3 is the one deliberate
  exception, and is explicit about it, mirroring `specs/004-transfers-and-rules`'s own T037
  precedent).
- This feature's `tasks.md` was revised twice already, after two `/speckit-analyze` passes
  found and fixed nine issues total. First pass (F1-F6): `bayes_accuracy.py`'s module boundary
  now matches `plan.md` and the diagrams (F1); the retrospective outcome model distinguishes a
  safe decline from a wrong guess (F2, T030/T031/T031a/T034/T035); SC-005 gained T041a (F3);
  the margin's documentation is now part of T019 (F4); SC-002 gained an end-to-end assertion in
  T028 (F5); Principle IX's interpretation is recorded explicitly in `plan.md` rather than left
  implicit (F6). Second pass (F7-F9): `data-model.md`'s module boundary table gained
  `bayes_accuracy.evaluate()`'s own row (F7); T029 moved to `tests/test_bayes_accuracy.py`,
  since the leave-one-out adjustment it tests is private to `bayes_accuracy.py`, not a
  `bayes_classifier.py` function (F8); `research.md` D-008's stray `[--rules FILE]` mention was
  removed from `bayes-accuracy`'s signature, since no contract, task or FR ever defined what it
  would do (F9).
