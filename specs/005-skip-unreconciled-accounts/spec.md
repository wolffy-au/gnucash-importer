# Feature Specification: Per-Account Skip on Apply for Unresolved Reconciliation Mismatches

**Feature Branch**: `005-skip-unreconciled-accounts`

**Created**: 2026-12-21

**Status**: Draft

**Input**: User description: "When `import --apply` would be blocked because one mapped
account's proposed rows introduce a new reconciliation mismatch, let the user explicitly opt
in to excluding just that account's rows from the write, so every other account's rows are
still written in the same run, instead of either giving up entirely or hand-splitting the
export file by account first."

## Issue Traceability

| Source | Scope |
|---|---|
| Constitution v1.3.0 amendment | Adds the per-account skip exception to Principle VII (Financial Data Accuracy); this spec implements it. |
| `specs/002-mvp-import-reconcile` FR-011 | The default-blocking behaviour this feature's opt-in path narrows the scope of, without changing the default. |
| `specs/003-imbalance-adjustment` FR-002, FR-011 | A structurally different opt-in exception to the same block (per-split correction rather than per-account exclusion); both specs' FR texts cross-reference this one. |

## Clarifications

### Session 2026-12-21

- Q: Should this be specified by editing `specs/002-mvp-import-reconcile/spec.md` in place?
  → A: No; a separate follow-on feature spec, following `specs/003-imbalance-adjustment`'s own
  precedent, since 002 already shipped. The implementation (commit `40fcf6b`) and its tests
  shipped ahead of this spec; this document formalises behaviour already in production, caught
  by a `spec-alignment` review before a release.
- Q: Does skipping an account retry or resolve its mismatch in any way? → A: No. The mismatch
  is reported exactly as it would be without the flag; the flag only withholds that account's
  rows from this run's write. It never corrects an existing split (that is
  `specs/003-imbalance-adjustment`'s separate, opt-in mechanism) and never re-runs duplicate
  detection or reconciliation differently for that account; when both flags are given, a
  skipped account's rows are withheld, so a correction from that other flag can never apply to
  an account this flag has excluded.
- Q: What exactly gets withheld for a skipped account — only its brand-new rows, or everything
  that would touch it? → A: Everything this run would otherwise write for it: new rows,
  transfer pairs with either leg in that account, categorisation outcomes for its rows, and
  (with `specs/003-imbalance-adjustment`'s `--allow-imbalance-adjustment` also given) any
  amount-mismatch correction for that account.

## User Scenarios & Testing

![Use case diagram: per-account skip on apply](diagrams/use-cases.svg)

*Use cases: `--skip-unreconciled-accounts` extends apply only when at least one mapped account
would introduce a new mismatch; every other account's rows write exactly as today. Source:
[`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Import the accounts that reconcile, without giving up on the whole run (Priority: P1)

A user whose export maps several accounts, only one of which has an unexplained reconciliation
mismatch, can import every other account's rows in the same run instead of being blocked
entirely or having to split the export file by account first and run the tool once per subset.

**Why this priority**: This is the entire feature; without it, one problem account anywhere in
a multi-account export blocks every account's rows, and the only workaround is manually
splitting the CSV by account and running the tool repeatedly.

**Independent Test**: Run the same multi-account import twice against a book where one mapped
account already has an unrelated, pre-existing extra entry that makes its closing balance
disagree with the bank, once without and once with `--skip-unreconciled-accounts`. The first
run writes nothing and exits with the existing reconciliation-failure code. The second writes
every other account's rows, writes nothing for the mismatched account, names it in the output,
and exits successfully.

**Acceptance Scenarios**:

1. **Given** a run where every mapped account reconciles, **When** `--apply
   --skip-unreconciled-accounts` runs, **Then** output and the resulting book are identical to
   running without the flag (it has no observable effect).
2. **Given** a run where exactly one of several mapped accounts would introduce a new mismatch,
   **When** `--apply` runs without `--skip-unreconciled-accounts`, **Then** the book is
   unchanged and the run fails exactly as it does today (FR-011 of
   `specs/002-mvp-import-reconcile`).
3. **Given** the same run, **When** `--apply --skip-unreconciled-accounts` runs, **Then** every
   account that reconciles has its rows written normally, the mismatched account has none of
   its new rows, transfer pairs, categorisation outcomes or corrections written, and the run
   exits successfully.
4. **Given** every mapped account would introduce a new mismatch, **When** `--apply
   --skip-unreconciled-accounts` runs, **Then** nothing is written, every account is named as
   skipped, and the run still exits successfully (there is nothing left to refuse).

![Activity diagram: apply with the per-account skip](diagrams/activity-skip-apply.svg)

*Activity: reconciliation runs exactly as spec 002; without the flag an unresolved mismatch
still blocks the whole run exactly as before; with the flag, each mismatched account's rows
are filtered out of the write before the normal backup/write/post-write-reconciliation steps,
and every skipped account is named in both the preview and the final output. Source:
[`diagrams/activity-skip-apply.puml`](diagrams/activity-skip-apply.puml).*

![State machine: one mapped account's outcome this run](diagrams/state-account-outcome.svg)

*State machine: an account-level view (not per incoming row, unlike spec 003's
`state-incoming-row-correction.puml`), since this feature's unit of exclusion is the whole
account, not one row. Source:
[`diagrams/state-account-outcome.puml`](diagrams/state-account-outcome.puml).*

---

### User Story 2 - Know at a glance which accounts were skipped, and why (Priority: P1)

A user running with the flag can tell, from the tool's own preview and apply output alone,
exactly which accounts were excluded and that their mismatch is unresolved, not silently
dropped.

**Why this priority**: An exclusion that is not clearly named would hide a real discrepancy,
which is exactly what Principle VII exists to prevent — the same reasoning
`specs/003-imbalance-adjustment` applied to its own opt-in exception.

**Independent Test**: Run an import with the flag against a book with one mismatched account
among several; grep stdout for the mismatched account's full name under both the dry-run
preview and (with `--apply`) the reconciliation section; confirm the same account appears in a
dedicated "skipping" list naming it by full account name.

**Acceptance Scenarios**:

1. **Given** a dry-run preview (no `--apply`) where the flag would exclude one or more
   accounts, **When** the preview is printed, **Then** every account the flag would exclude is
   named in a dedicated section, distinct from the normal per-account reconciliation lines,
   and the run exits successfully rather than with the usual reconciliation-failure code.
2. **Given** a successful apply that excluded one or more accounts, **When** the run's final
   output is printed, **Then** the transactions actually written are counted normally (per
   `specs/002-mvp-import-reconcile` FR-010), and the excluded accounts remain visible from the
   preview section printed earlier in the same run's output.
3. **Given** no account is excluded, **When** the flag is passed anyway, **Then** no "skipping"
   section is printed at all: output is unchanged from running without it.

---

### Edge Cases

- What happens when an incoming row's transfer pair spans a skipped account and a clean one?
  The whole pair is excluded: writing only one leg of a transfer would leave the other
  account's half missing from the book, which is worse than withholding both legs for later.
- What happens when `--allow-imbalance-adjustment` (`specs/003-imbalance-adjustment`) and this
  flag are both given, and a skipped account also has an `AMOUNT_MISMATCH` candidate? That
  correction is excluded along with the rest of the account's rows: a skipped account gets no
  writes of any kind this run, correction included.
- What happens to the post-write reconciliation safety check (`specs/002-mvp-import-reconcile`
  D-005) for an account that was skipped? It is excluded from that check too (FR-004): its
  mismatch was never something this run attempted to resolve, so it cannot fail a check for a
  write that never happened.
- What happens when every mapped account is skipped? Nothing is written, the run still exits
  successfully (there is no longer anything to refuse), and every account is named as skipped.
- What happens when the flag is combined with `--accept-possible-duplicate` for a row in a
  skipped account? The acceptance has no effect this run: an accepted possible duplicate for a
  skipped account's row is still excluded from the write, exactly like any other row in that
  account.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | The skip flag as an `<<extend>>` of apply, scoped to runs with at least one mismatched account. |
| Activity | [Used](diagrams/activity-skip-apply.puml) | Where the per-account filter sits relative to spec 002's reconciliation, write and post-write-reconciliation steps. |
| State machine | [Used](diagrams/state-account-outcome.puml) | An account-level outcome (Agrees/Written vs. Mismatched→Blocking/Skipped), new because this feature's unit is the account, not the row spec 002/003's own state machines model. |
| Timing | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/timing-balance-window.puml) | The filter decides *whether* an account's rows are written, not the export-window timing those rows are reconciled against; spec 002's own diagram is unchanged. |
| Sequence | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/sequence-import-run.puml) | No new interaction step: the filter narrows the inputs `apply_batch` already receives (`_rows_to_write`-style filtering in `cli.py`), it does not add a call. |
| Class (conceptual) | Not used | No new domain entity: this feature reuses `ReconciliationResult`'s existing `account`/`status`/`introduced_difference` fields to decide what to exclude; it defines no new type. |
| Object | Not used | Nothing a worked instance diagram would add beyond the activity/state diagrams above, given there is no new entity to instantiate. |
| Communication | Not used | Adds no information beyond the sequence diagram it reuses unchanged. |
| Interaction overview | Not used | Adds no information beyond the activity diagram. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/component-modules.puml) | No new module boundary: the filter lives inside `cli.py`'s existing `_run_import`. |
| Package | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/package-modules.puml) | No new source package. |
| Profile | Not used | No custom UML stereotypes are needed; same as specs 002 and 003. |

Diagrams unique to this feature are stored in `specs/005-skip-unreconciled-accounts/diagrams/`;
four more are reused unchanged from `specs/002-mvp-import-reconcile` rather than redrawn:
Timing, Sequence, Component and Package.

![Sequence diagram: an apply run, unchanged from spec 002](../002-mvp-import-reconcile/diagrams/sequence-import-run.svg)

*Sequence: the per-account filter this feature adds narrows which rows reach the same
backup/write/post-write-reconciliation sequence spec 002 already defined — no new participant
or call. Source:
[`specs/002-mvp-import-reconcile/diagrams/sequence-import-run.puml`](../002-mvp-import-reconcile/diagrams/sequence-import-run.puml).*

## Requirements

### Functional Requirements

- **FR-001**: `import --apply` MUST accept an opt-in `--skip-unreconciled-accounts` flag. Its
  absence MUST leave every behaviour of `specs/002-mvp-import-reconcile` FR-011 and
  `specs/003-imbalance-adjustment` FR-002/FR-011 completely unchanged: one mismatching account
  still blocks the whole run with a non-zero exit code and no change to the book.
- **FR-002**: With the flag given, for every mapped account whose proposed rows would
  introduce a new reconciliation mismatch (per `specs/002-mvp-import-reconcile` FR-011's own
  `introduced_difference` check), the run MUST exclude from the write: every new row mapped to
  that account, every transfer pair with either leg in that account, every categorisation
  outcome for a row mapped to that account, and (when
  `specs/003-imbalance-adjustment`'s `--allow-imbalance-adjustment` is also given) every
  amount-mismatch correction for that account.
- **FR-003**: Every account not excluded by FR-002 MUST have its rows written exactly as it
  would without this flag, in the same run and the same write (one backup, one atomic
  replace).
- **FR-004**: Every account excluded by FR-002 MUST be named, by its full account name, in a
  dedicated section of the dry-run preview output, distinct from the per-account reconciliation
  lines. This exclusion MUST NOT be reported as the usual reconciliation-failure error, and the
  run's exit code MUST be the normal success code when no other error applies. An excluded
  account MUST also be excluded from the post-write reconciliation safety check (`specs/
  002-mvp-import-reconcile` D-005): its mismatch was never attempted this run, so it cannot
  fail a check for a write that never happened.
- **FR-005**: `--skip-unreconciled-accounts` MUST have no observable effect on a run where no
  mapped account would introduce a new mismatch.
- **FR-006**: Excluding an account's rows MUST NOT modify, correct or otherwise touch any
  existing transaction or split in the book; it only withholds what this run would have added
  for that account. The account's mismatch remains exactly as unresolved as it would be without
  the flag.

### Key Entities

No new domain entity: this feature reuses `specs/002-mvp-import-reconcile`'s
`ReconciliationResult` (specifically its `account`, `status` and `introduced_difference`
fields) to decide which accounts' rows to exclude, and reuses the existing `ImportedTransaction`
/ `TransferPair` / `CategorisationOutcome` / `DuplicateResult` records to perform the exclusion.

## Success Criteria

### Measurable Outcomes

- **SC-001**: A user whose multi-account import is blocked by exactly one account's unresolved
  mismatch can import every other account's rows in the same run, with no manual CSV splitting
  and no change to the mismatched account.
- **SC-002**: Every account a run excludes is identifiable, from the tool's own output alone,
  by full account name, without opening GnuCash or re-running the tool another way.
- **SC-003**: Without the new flag, every existing test and documented behaviour of `import
  --apply` from `specs/002-mvp-import-reconcile` and `specs/003-imbalance-adjustment` continues
  to pass unchanged.
- **SC-004**: No excluded account's existing data changes at all; only the set of rows written
  this run differs from an unflagged run.

## Assumptions

- "Mapped account" means exactly what `specs/002-mvp-import-reconcile` means by it: an account
  the export's rows resolve to via the book's account map, not every account in the book.
- The flag is a run-level switch, not a per-row acceptance like
  `--accept-possible-duplicate`: there is no mechanism to skip only some of a mismatched
  account's rows while writing others from the same account in the same run.
- This feature does not attempt to explain or narrow down *why* an account mismatches, unlike
  `specs/003-imbalance-adjustment`'s identified-cause matching; it is agnostic to the cause and
  simply withholds that account's rows until the user resolves it by hand or with a future run.
