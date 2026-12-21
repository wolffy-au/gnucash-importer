# Feature Specification: MVP Import and Reconcile

**Feature Branch**: `feature/002-mvp-import-reconcile`

**Created**: 2026-12-19

**Status**: Draft

**Input**: Implement GitHub issues 11-15: prove a GnuCash write path, detect duplicates, reconcile balances, import transactions, and mark matched splits reconciled.

## Clarifications

### Session 2026-12-19

- Q: Should an import be allowed when the bank and book already disagree before the import, but the proposed new rows do not make the disagreement worse? → A: Allow apply while prominently labeling the mismatch as preexisting, provided the proposed import introduces no additional mismatch.
- Q: If reconciliation is checked again after writing and finds a mismatch, should the tool restore the original book or leave the written transactions and report the mismatch? → A: Leave the written transactions in place and report the mismatch as a failed run.
- Q: How should the user accept possible duplicate rows before an import? → A: Approve each possible duplicate separately by source file and line.

## Issue Traceability

| Issue | Scope |
|---|---|
| #11 | Prove and record the GnuCash write path on synthetic plain and gzip books. |
| #12 | Classify existing, repeated and possible-duplicate rows read-only. |
| #13 | Compare opening and closing balances and block unsafe writes. |
| #14 | Preview or apply new transactions safely, atomically and idempotently. |
| #15 | Mark matched tool-imported splits reconciled after exact balance agreement. |

## User Scenarios & Testing

![Use case diagram: import and reconcile MVP](diagrams/use-cases.svg)

*Use cases: the user previews or applies an import and can reconcile matched tool-imported
splits. Duplicate detection and balance reconciliation are supporting capabilities used by both
preview and apply. Source: [`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Prove the GnuCash write path (Priority: P1)

A maintainer can evaluate a prototype that adds one balanced transaction to a synthetic GnuCash book containing lots, prices and scheduled transactions, in both plain and gzip form.

**Why this priority**: It removes the main write risk before dependent import and reconciliation work begins.

**Independent Test**: A synthetic round-trip test inserts one transaction, verifies only the expected transaction data changed, and opens the result successfully in GnuCash with no Check & Repair problems.

**Acceptance Scenarios**:

1. **Given** a synthetic plain GnuCash book with lots, prices and scheduled transactions, **When** the prototype writes one balanced transaction, **Then** GnuCash opens the book and Check & Repair reports no problems.
2. **Given** a synthetic gzip GnuCash book, **When** the prototype writes one balanced transaction, **Then** round-trip checks show no other data changed.
3. **Given** a supported write implementation, **When** the prototype decision is recorded, **Then** the record states whether a forked or patched gnewcash implementation remains a dependency.

---

### User Story 2 - Detect existing transactions (Priority: P1)

A user can run duplicate detection without changing the book and see which export rows are new, duplicate, or possible duplicates.

**Why this priority**: The importer must never silently add transactions already in the book or discard legitimate repeat purchases.

**Independent Test**: Re-importing the same export and an overlapping export finds no new rows for already-matched transactions.

**Acceptance Scenarios**:

1. **Given** an export row and a matching split in the mapped account, **When** duplicate detection runs, **Then** the row is reported as duplicate.
2. **Given** two real identical purchases, **When** both match existing or incoming rows, **Then** both remain count-aware and neither is dropped as a batch duplicate.
3. **Given** a row that matches amount and date but not description, **When** it falls within the possible-duplicate window, **Then** it is reported as a possible duplicate and is not silently added or dropped.
4. **Given** an account with bank transaction ids, **When** both sides have ids, **Then** matching on those ids takes precedence over description matching.
5. **Given** duplicate detection runs, **When** output or logs are produced, **Then** no account number or account `online_id` is shown beyond the final four digits.
6. **Given** several possible duplicates, **When** the user approves them, **Then** acceptance is recorded separately for each source file and line.

---

### User Story 3 - Reconcile the bank balance before writing (Priority: P1)

Before writing, a user can see whether the book plus new rows agrees with the bank opening and closing balances.

**Why this priority**: A balance mismatch must block unsafe writes and distinguish preexisting disagreement from disagreement caused by the import.

**Independent Test**: Reconciliation reports an agreement, mismatch, or unavailable check for each mapped account without changing the book.

**Acceptance Scenarios**:

1. **Given** a format with balance data and a matching book-plus-new-row balance, **When** reconciliation runs, **Then** the account is reported as agreed with the bank, including the difference.
2. **Given** a format with balance data and a mismatch, **When** reconciliation runs, **Then** the mismatch and difference are reported and `--apply` is blocked.
3. **Given** transactions dated after the export's last date, **When** reconciliation calculates balances, **Then** those transactions do not affect the export-window result.
4. **Given** a format with no balance column, **When** reconciliation runs, **Then** the account is reported as not verifiable and no false mismatch is raised.
5. **Given** a mismatch that existed before the import, **When** the new rows do not add a mismatch, **Then** reconciliation labels the mismatch as preexisting and clearly allows dry-run review or explicitly approved apply.

---

### User Story 4 - Import new transactions safely (Priority: P1)

A user can preview or apply only rows identified as new, with the opposite side posted to an imbalance account and full batch traceability.

**Why this priority**: This is the first version that writes bank exports into GnuCash while preserving safety and idempotency.

**Independent Test**: Dry run changes nothing; applying a synthetic import writes only new rows, remains balanced, and can be repeated without adding duplicates.

**Acceptance Scenarios**:

1. **Given** an import run without `--apply`, **When** preview completes, **Then** the book is unchanged.
2. **Given** a balance mismatch or validation error, **When** apply is requested, **Then** the book is untouched.
3. **Given** one or more new rows, **When** apply succeeds, **Then** each transaction balances and every existing transaction remains unchanged.
4. **Given** the same import is applied twice, **When** duplicate detection runs before the second write, **Then** no additional transactions are added.
5. **Given** a post-write reconciliation mismatch, **When** it is detected, **Then** the written transactions remain in the book and the run is reported as failed.
6. **Given** a bank transaction id, **When** apply writes a transaction, **Then** the split stores the id as `online_id`.

---

### User Story 5 - Mark matched splits reconciled (Priority: P2)

After a balanced import, a user can mark matched imported and existing splits reconciled only when the account balance is exact and no unaccepted possible duplicate is involved.

**Why this priority**: It removes a manual reconciliation pass while limiting writes to a narrow reconciled-state update.

**Independent Test**: A reconciliation preview proves that only reconciled state and reconciled date change on existing matched splits.

**Acceptance Scenarios**:

1. **Given** an account whose reconciled balance differs from the bank closing balance, **When** reconcile is requested, **Then** no split is marked reconciled.
2. **Given** a possible duplicate without explicit user acceptance, **When** reconcile runs, **Then** that split is never marked reconciled.
3. **Given** matched imported splits, **When** reconciliation is applied, **Then** each matched split has reconciled state `y` and the statement date.
4. **Given** matched existing splits, **When** reconciliation is applied, **Then** only reconciled state and reconciled date change.

---

### Edge Cases

![State machine for one incoming row](diagrams/state-incoming-row.svg)

*State machine: incoming rows become duplicates on an exact id or amount/date/description
match, become possible duplicates for a three-day amount/date match, and are written only when
accepted or confirmed. Source:
[`diagrams/state-incoming-row.puml`](diagrams/state-incoming-row.puml).*

![Object examples of split-level duplicate matching](diagrams/object-duplicate-matching.svg)

*Object diagram: count-aware examples show two identical bank rows matching two distinct
existing splits, plus a differing-description row reported as possible within three calendar
days. Source:
[`diagrams/object-duplicate-matching.puml`](diagrams/object-duplicate-matching.puml).*

- Hand-entered transactions may have a description that differs or a date within three days of a bank row; these are possible duplicates, not automatic matches.
- Possible duplicates are accepted individually by source file and line; approving one row does not accept others.
- A format may have no balance column, making pre-write and post-write reconciliation unavailable.
- If post-write reconciliation finds a mismatch, the written transactions remain in the book and the failure is reported.
- The book may already disagree with the bank before an import; the result must identify that mismatch and distinguish it from a newly introduced mismatch.
- The result may contain no new rows; no transaction is written and reconciliation remains idempotent.
- GnuCash may hold the book open or leave a lock file; apply must refuse with no modification.
- Repeated account values or split matches may be ambiguous; no uncertain match or write is silently accepted.

## Decisions

- **D-001 — Write path**: Issue #11 is settled in favour of a minimal writer, not gnewcash.
  The round-trip prototype proved it on synthetic plain and gzip books with lots, a price and
  a scheduled transaction; gnewcash is removed as a dependency. See `research.md` for the
  prototype evidence and the open currency-hardcoding risk it leaves for User Story 4.
- **D-002 — Possible duplicates**: a hand-entered or otherwise differing description is a
  possible duplicate when it matches amount and falls within three calendar days of the bank
  row. Possible duplicates require explicit user acceptance before write or reconciliation.
- **D-003 — Preexisting mismatch**: a mismatch that existed before the import is reported
  separately. Apply may proceed when the proposed import does not introduce an additional
  mismatch, but any mismatch caused by the proposed import blocks apply.
- **D-004 — Reconciled scope**: option B for issue #15. The tool marks only splits it imports;
  it does not amend reconciled state or date on existing hand-entered splits.
- **D-005 — Post-write mismatch**: if post-write reconciliation finds a mismatch, the tool
  leaves the attempted transactions in place, reports the mismatch and does not declare the
  run successful.
- **D-006 — Possible-duplicate acceptance**: the user approves each possible duplicate
  separately by source file and line. One possible duplicate is not approved by approving
  another, and unaccepted rows are never written or marked reconciled.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | User import, preview and reconciliation actor flows. |
| Activity | [Used](diagrams/activity-import-flow.puml) | End-to-end validation, duplicate, reconciliation and apply flow. |
| State machine | [Used](diagrams/state-incoming-row.puml) | Incoming-row and reconciliation outcome states. |
| Timing | [Used](diagrams/timing-balance-window.puml) | Three-day duplicate window and export-end-date reconciliation behavior. |
| Sequence | [Used](diagrams/sequence-import-run.puml), [reconcile run](diagrams/sequence-reconcile-run.puml) | Import and separate reconcile interactions. |
| Class (conceptual) | [Used](diagrams/class-domain.puml) | Core entities and relationships. |
| Object | [Used](diagrams/object-duplicate-matching.puml) | Worked split-level duplicate and possible-duplicate examples. |
| Communication | Not used | Adds no information beyond the sequence diagram. |
| Interaction overview | Not used | Adds no information beyond the activity/sequence diagrams. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | [Used in plan.md](diagrams/component-modules.puml) | Architectural module boundaries. |
| Package | [Used in plan.md](diagrams/package-modules.puml) | Source-package boundaries. |
| Profile | Not used | No custom UML stereotypes are needed. |

Behavior diagrams for this feature are stored in `specs/002-mvp-import-reconcile/diagrams/`.

## Requirements

![Activity diagram of the MVP import and reconciliation flow](diagrams/activity-import-flow.svg)

*Activity: the run validates and classifies data, previews by default, refuses unsafe apply
operations, and performs backup, atomic write, opposite-side posting and post-write
reconciliation. Source:
[`diagrams/activity-import-flow.puml`](diagrams/activity-import-flow.puml).*

### Functional Requirements

- **FR-001**: System MUST read existing transactions, transaction descriptions, split accounts, split amounts, reconciled states and split `online_id` values read-only.
- **FR-002**: Duplicate detection MUST compare incoming rows to splits belonging to the mapped account, not only whole transactions.
- **FR-003**: When both sides have transaction ids, duplicate detection MUST match the incoming
  row's transaction id (`IncomingRow.bank_id`) against the existing split's `online_id`
  (`ExistingSplit.online_id`) before fallback matching.
- **FR-004**: Without both sides having transaction ids, duplicate detection MUST use amount, date and normalised description.
- **FR-005**: Duplicate matching MUST be count-aware and preserve legitimate repeated purchases.
- **FR-006**: Rows with amount and date matches but different descriptions within three calendar days MUST be reported as possible duplicates.
- **FR-007**: Possible duplicates MUST never be automatically written or marked reconciled. Inclusion or reconciliation requires an explicit per-row acceptance identified by source file and line.
- **FR-008**: Account numbers and account `online_id` values MUST never be displayed or logged beyond their final four digits.
- **FR-009**: Reconciliation MUST calculate the book balance and the book-plus-new-row balance at the export's final date.
- **FR-010**: Reconciliation MUST report opening balance, closing balance and difference per mapped account.
- **FR-011**: A mismatch introduced by the proposed import MUST produce a non-zero exit code and block `--apply`. A mismatch that existed before the import MUST be reported separately and labeled preexisting; apply may proceed only if the proposed rows introduce no additional mismatch. With `--skip-unreconciled-accounts`, this block applies per account instead of to the whole run: the mismatching account's rows are named and excluded from the write, and every other account's rows are written (`contracts/cli.md`).
- **FR-012**: A format without balance information MUST report reconciliation as unavailable rather than as a match or mismatch.
- **FR-013**: Transactions dated after the export's final date MUST not affect reconciliation for that export.

![Timing diagram of the balance reconciliation window](diagrams/timing-balance-window.svg)

*Timing: only transactions through the export's final date contribute to the opening and
closing comparison. Preexisting and proposed-import differences are reported separately.
Source:
[`diagrams/timing-balance-window.puml`](diagrams/timing-balance-window.puml).*

- **FR-014**: An import run MUST support preview as the default and require `--apply` for modification.
- **FR-015**: Apply MUST write only rows classified as new unless the user has explicitly accepted the specific possible duplicate by source file and line.
- **FR-016**: Apply MUST post each new bank transaction's opposite side to an Imbalance account.
- **FR-017**: Apply MUST refuse to modify a book while GnuCash holds or locks it.
- **FR-018**: Apply MUST create a backup before modification and replace the book atomically.
- **FR-019**: Apply MUST leave existing transactions unchanged and preserve all unrelated book data.
- **FR-020**: Every written transaction MUST balance and carry traceability to its import batch.
- **FR-021**: Re-running the same import MUST add no transactions already found in the book.
- **FR-022**: The system MUST run reconciliation again after a write. On a mismatch, the system MUST leave the written transactions in place and report failure.
- **FR-023**: Reconciled marking MUST set only reconciled state and reconciled date on matched splits.
- **FR-024**: Reconciled marking MUST apply only when the account's reconciled balance agrees with the bank closing balance.
- **FR-025**: The implementation MUST prove the selected write path with synthetic plain and gzip GnuCash books containing lots, prices and scheduled transactions.
- **FR-026**: The write-path decision MUST remain traceable and MUST state whether gnewcash remains a dependency.

### Key Entities

![Sequence diagram of a successful MVP import run](diagrams/sequence-import-run.svg)

*Sequence: the CLI coordinates export parsing, book reads, split-level duplicate detection,
balance reconciliation and guarded writing. Source:
[`diagrams/sequence-import-run.puml`](diagrams/sequence-import-run.puml).*

![Sequence diagram of reconcile marking](diagrams/sequence-reconcile-run.svg)

*Reconciliation sequence: preview is read-only; apply changes only tool-imported matched splits
after exact account-balance agreement, and never marks unaccepted possible duplicates.
Source:
[`diagrams/sequence-reconcile-run.puml`](diagrams/sequence-reconcile-run.puml).*

![Conceptual class diagram of the MVP entities](diagrams/class-domain.svg)

*Conceptual class: incoming rows, existing transactions and splits, duplicate and reconciliation
results, and import-batch/write evidence. Source:
[`diagrams/class-domain.puml`](diagrams/class-domain.puml).*

- **ExistingSplit**: a book split with account, amount, reconciled state, reconciled date and optional `online_id`.
- **ExistingTransaction**: a book transaction with date, description and split collection.
- **IncomingRow**: a neutral export row with mapped account, date, amount, description and optional transaction id.
- **DuplicateResult**: new, duplicate, or possible-duplicate classification for each incoming row.
- **ReconciliationResult**: opening and closing balances, preexisting and new differences, agreement status and account.
- **ImportBatch**: a traceable set of written transactions and their source export rows.
- **WriteDecision**: a record of the selected GnuCash implementation, round-trip evidence and dependency impact.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Re-importing the same or any overlapping export leaves the new-row count at zero for every previously imported row.
- **SC-002**: Two identical legitimate purchases remain as two distinct rows in duplicate detection tests.
- **SC-003**: A row with amount/date agreement but no description agreement within three calendar days is reported possible and never silently added unless that exact source file and line is individually accepted.
- **SC-004**: Account numbers and `online_id` values never appear in output or logs beyond their final four digits in the privacy test suite.
- **SC-005**: An imported mismatch gives a non-zero exit code and leaves the book byte-for-byte unchanged; a labeled preexisting mismatch may proceed only when no additional mismatch is introduced.
- **SC-006**: Dry-run output is produced for every import and apply changes no bytes without `--apply`.
- **SC-007**: Every successful applied batch consists entirely of balanced transactions and leaves all existing transactions unchanged.
- **SC-008**: The post-write reconciliation check passes or, on mismatch, leaves the written transactions in place and returns a failed result before the run is declared successful.
- **SC-009**: GnuCash opens synthetic plain and gzip books after the selected writer and reconciliation operations, and Check & Repair reports no problems.
- **SC-010**: Reconciled marking modifies no fields except reconciled state and reconciled date on matched splits.

## Assumptions

- The selected write implementation is a minimal writer, proven by round-trip tests rather
  than by GnuCash's own Check & Repair, which this environment cannot run; gnewcash is not a
  dependency.
- Possible duplicates use a three-calendar-day date window and require user acceptance before write or reconciliation.
- A preexisting bank/book mismatch may remain visible during a successful apply only when the run clearly labels it as preexisting and the import itself does not introduce an additional mismatch.
- The MVP treats transfers as two separate transactions through Imbalance.
- Existing GnuCash import and reconciliation state uses the GnuCash XML concepts exposed by the chosen writer.
- Issue 11 is a prototype and design decision, while issues 12-15 deliver the MVP implementation.
