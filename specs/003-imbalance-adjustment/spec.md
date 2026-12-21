# Feature Specification: Opt-In Split Correction for Identified Reconciliation Mismatches

**Feature Branch**: `feature/003-imbalance-adjustment`

**Created**: 2026-12-19

**Status**: Draft

**Input**: User description: "When `import --apply` would introduce a reconciliation mismatch
that is explained by a specific existing transaction entered with the wrong amount, let the
user explicitly opt in to correcting that transaction — the way GnuCash's own register does,
by fixing the split's amount and posting the difference to Imbalance for later review —
instead of writing a redundant new transaction or refusing to write at all."

## Issue Traceability

| Source | Scope |
|---|---|
| Constitution v1.2.0 amendment | Adds the opt-in split-correction exception to Principle VI (Non-Destructive Changes), with Principle VII (Financial Data Accuracy) pointing at it; this spec implements it. |
| `specs/002-mvp-import-reconcile` FR-002..FR-007 (`duplicate.py`) | The matching tiers this feature adds one new tier to, without changing the existing ones. |
| `specs/002-mvp-import-reconcile` FR-011 | The default-blocking behaviour this feature's opt-in path resolves a specific, identified cause of, without changing the default. |
| `specs/005-skip-unreconciled-accounts` | A later, structurally different opt-in exception to the same FR-011 block: per-account exclusion from the write instead of per-split correction. FR-002 and FR-011 above cross-reference it. |

## Clarifications

### Session 2026-12-19

- Q: Should resolving a mismatch be the new default for `--apply`, or an explicit opt-in flag?
  → A: Explicit opt-in flag (`--allow-imbalance-adjustment`); without it, behaviour is
  unchanged from `specs/002-mvp-import-reconcile`.
- Q: How should a correction be surfaced so the user can find and review it later? → A: A
  review-flagging memo on the new Imbalance split, plus a prominent line in both the dry-run
  preview and the post-apply success output.
- Q: Should this be specified by editing `specs/002-mvp-import-reconcile/spec.md` in place?
  → A: No; a separate follow-on feature spec, since 002 already shipped.
- Q: Does the flag cover every reconciliation mismatch, or only one where a specific existing
  transaction can be identified as the cause? → A: Only an identified cause — an existing
  split matching an incoming row's date (within the existing duplicate-detection window) and
  exact description, with amount the one field that differs. Any other mismatch still blocks
  `--apply` exactly as today; the tool never guesses at an unexplained difference.
- Q: How is an identified mismatch actually resolved — a new, separate adjusting transaction,
  or a correction to the existing transaction? → A: Correct the existing transaction: rewrite
  its matched split's amount to the bank-confirmed figure from the incoming row, then add
  exactly one new split, in an Imbalance account, to keep that transaction balanced. The
  incoming row is never written as its own separate transaction once it has corrected an
  existing one.
- Q: Does each identified candidate need individual acceptance (like
  `--accept-possible-duplicate`), or does the one flag authorize every candidate in the run?
  → A: The one flag (`--allow-imbalance-adjustment`) authorizes every identified candidate in
  the run; no per-row naming.

## User Scenarios & Testing

![Use case diagram: opt-in split correction](diagrams/use-cases.svg)

*Use cases: `--allow-imbalance-adjustment` extends apply only for a row duplicate detection
has identified as the same real-world transaction with a wrong existing amount; any other
blocking mismatch is refused exactly as today. Source:
[`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Opt in to correcting an identified mismatch instead of being blocked (Priority: P1)

A user whose proposed import would otherwise be blocked by a reconciliation mismatch can
choose, per run, to let the tool correct the one existing transaction it can reliably
identify as the real cause — never a mismatch it cannot explain.

**Why this priority**: This is the entire feature; without it, an identified wrong-amount
entry still has to be fixed by hand in GnuCash before any import can succeed.

**Independent Test**: Run the same import twice against a book containing one hand-entered
transaction with the wrong amount for a real bank deposit, once without and once with
`--allow-imbalance-adjustment`. The first run writes nothing and exits with the existing
reconciliation-failure code. The second corrects that transaction's split to the bank's
amount, adds one new Imbalance split, writes no separate transaction for the incoming row,
and the account's closing balance now agrees with the bank's.

**Acceptance Scenarios**:

1. **Given** an import that would block `--apply` because of an incoming row matching an
   existing split's date and description but not its amount, **When** `--apply` runs without
   `--allow-imbalance-adjustment`, **Then** the book is unchanged and the run fails exactly as
   it does today (FR-011 of `specs/002-mvp-import-reconcile`).
2. **Given** the same import, **When** `--apply --allow-imbalance-adjustment` runs, **Then**
   the matched existing split's amount is corrected to the incoming row's amount, one new
   split is added to that transaction in Imbalance to keep it balanced, the incoming row is
   not written as a separate transaction, and the account's closing balance now agrees with
   the bank's.
3. **Given** several identified candidates across different accounts in one run, **When**
   `--allow-imbalance-adjustment` is used, **Then** every one is corrected without any further
   per-row naming.
4. **Given** a reconciliation mismatch with no existing split matching any incoming row's date
   and description, **When** `--allow-imbalance-adjustment` is given, **Then** that mismatch
   still blocks `--apply` exactly as without the flag.
5. **Given** no incoming row matches an existing split this way, **When**
   `--allow-imbalance-adjustment` is passed anyway, **Then** it has no effect: output is
   unchanged from running without it.

![Activity diagram: apply with the opt-in split correction](diagrams/activity-corrected-apply.svg)

*Activity: classification now includes the new amount-mismatch tier; without the flag an
unresolved mismatch still blocks exactly as spec 002; with the flag, every identified
candidate is corrected before the normal new-row write and post-write reconciliation, and
any mismatch still unexplained after that still blocks. Source:
[`diagrams/activity-corrected-apply.puml`](diagrams/activity-corrected-apply.puml).*

![State machine: one incoming row's outcome, including amount-mismatch](diagrams/state-incoming-row-correction.svg)

*State machine: extends spec 002's incoming-row states with AmountMismatch (date and
description match an unconsumed, `online_id`-free existing split; amount differs), which
without the flag stays unresolved (contributing to a blocking account mismatch) and with the
flag moves through Correcting to Corrected. Source:
[`diagrams/state-incoming-row-correction.puml`](diagrams/state-incoming-row-correction.puml).*

---

### User Story 2 - Find and fix what was corrected, later (Priority: P1)

A user who ran an adjusted apply can later find every correction, both in the tool's own
output and by opening the book's Imbalance account, and tell at a glance that it is a
tool-made correction standing in for a human review, not a real bank line.

**Why this priority**: A correction that cannot be found again just hides a discrepancy,
which is exactly what Principles VI and VII exist to prevent.

**Independent Test**: After an adjusted apply, grep the run's stdout for the account and the
old/new amounts, then open the book and confirm the corrected split now shows the bank's
amount, the new Imbalance split carries a review-flagging memo naming both amounts, and the
import batch records the correction alongside the run's other writes.

**Acceptance Scenarios**:

1. **Given** a dry-run preview (no `--apply`) where `--allow-imbalance-adjustment` would
   correct a split, **When** the preview is printed, **Then** every candidate's account, old
   amount and new amount are shown before the user decides whether to add
   `--apply --allow-imbalance-adjustment`.
2. **Given** a successful adjusted apply, **When** the run's final summary line is printed,
   **Then** it names every corrected account with its old and new amount, in addition to the
   normal "Wrote N transaction(s)" count.
3. **Given** a corrected split, **When** it is inspected in GnuCash or read back by the tool,
   **Then** its amount is the bank's confirmed figure, the same transaction carries exactly
   one new split in Imbalance whose memo marks it as needing manual review and names the old
   and new amounts, the correction is traceable to the run's import batch, and no other field
   of any existing transaction or split has changed.

![Sequence diagram: an apply run with the correction flag](diagrams/sequence-corrected-apply.svg)

*Sequence: resolving every amount-mismatch candidate happens before the normal new-row write
and shares the same backup/atomic-replace/post-write-reconciliation steps as spec 002; only
the correction step and the final naming of every corrected account are new. Source:
[`diagrams/sequence-corrected-apply.puml`](diagrams/sequence-corrected-apply.puml).*

![Object diagram: one identified mismatch corrected, worked example](diagrams/object-correction-example.svg)

*Object diagram: synthetic before/after of one hand-entered split (5497.37) corrected to the
bank's confirmed amount (5500.43), with the new Imbalance split (−3.06) and its review memo.
Source: [`diagrams/object-correction-example.puml`](diagrams/object-correction-example.puml).*

---

### Edge Cases

- What happens when the matched existing split already carries an `online_id`? It is never an
  amount-mismatch candidate (FR-006): a split with an `online_id` is reliably known to be a
  prior tool or bank-import write, so a wrong amount there is a different kind of problem,
  out of scope for this feature.
- What happens when two incoming rows could both match the same existing split (same date and
  description, each a different amount)? Count-aware consumption applies exactly as today's
  duplicate matching: the first row to match consumes that split; the second finds no
  unconsumed match and is classified on its own merits.
- What happens when an account's reconciliation is `UNAVAILABLE` (no balance column)?
  Amount-mismatch classification and correction are unaffected — they work at the row/split
  level from the incoming row's own amount, not from the account-level Balance column — but
  with no bank closing balance to compare, the account's own reconciliation line still reports
  `UNAVAILABLE`, same as today.
- What happens when post-write reconciliation (checked again after writing) still finds a
  mismatch, corrections included? The run reports failure in place per `specs/
  002-mvp-import-reconcile`'s existing post-write-mismatch decision (D-005); every write made
  in the run — new transactions and corrections alike — stays in the book.
- What happens when the correction would change a split's sign (a genuinely different bank
  amount, not just a typo)? The correction still applies exactly as computed; no special case
  — the incoming row's amount is trusted as the bank's confirmed figure.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | The opt-in flag as an `<<extend>>` of apply, scoped to identified candidates only. |
| Activity | [Used](diagrams/activity-corrected-apply.puml) | Classification, the block-vs-correct branch, and where correction sits relative to the normal write and post-write reconciliation. |
| State machine | [Used](diagrams/state-incoming-row-correction.puml) | Extends spec 002's incoming-row states with AmountMismatch, Correcting and Corrected. |
| Timing | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/timing-balance-window.puml) | Correction works at the row/split level, not a new timing concern; the export-window timing it reuses is exactly `specs/002-mvp-import-reconcile`'s own, embedded below. |
| Sequence | [Used](diagrams/sequence-corrected-apply.puml) | Where the correction step fits around spec 002's existing apply sequence. |
| Class (conceptual) | [Used](diagrams/class-domain.puml) | The new Amount correction entity and its relationships to a `DuplicateResult`, the matched split and the import batch. |
| Object | [Used](diagrams/object-correction-example.puml) | A worked synthetic before/after example of one corrected split. |
| Communication | Not used | Adds no information beyond the sequence diagram. |
| Interaction overview | Not used | Adds no information beyond the activity/sequence diagrams. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/component-modules.puml) | No new module boundary; `plan.md` embeds spec 002's own component diagram directly rather than redrawing it. |
| Package | [Unchanged (see 002)](../002-mvp-import-reconcile/diagrams/package-modules.puml) | No new source package; `plan.md` embeds spec 002's own package diagram directly. |
| Profile | Not used | No custom UML stereotypes are needed; same as spec 002. |

Diagrams unique to this feature are stored in `specs/003-imbalance-adjustment/diagrams/`;
three more are reused unchanged from `specs/002-mvp-import-reconcile`, rather than redrawn:
Timing (below), and Component/Package (embedded in `plan.md`, next to the code they describe).

![Timing diagram: export-window timing, unchanged from spec 002](../002-mvp-import-reconcile/diagrams/timing-balance-window.svg)

*Timing: the three-day duplicate window and export-end-date reconciliation behaviour this
feature's row-level correction sits inside, exactly as `specs/002-mvp-import-reconcile`
defined it — no new timing concern. Source:
[`specs/002-mvp-import-reconcile/diagrams/timing-balance-window.puml`](../002-mvp-import-reconcile/diagrams/timing-balance-window.puml).*

## Requirements

### Functional Requirements

- **FR-001**: Duplicate detection MUST add one new classification, `AMOUNT_MISMATCH`: an
  incoming row matching an unconsumed existing split's account, within the existing
  duplicate-detection date window, and by exact normalised description, but whose amount
  differs, is `AMOUNT_MISMATCH` rather than `NEW`. This tier is checked alongside the existing
  `DUPLICATE`/`POSSIBLE_DUPLICATE`/`NEW` tiers from `specs/002-mvp-import-reconcile`
  FR-002..FR-007, consumes the matched split the same count-aware way, and never changes those
  existing tiers' own matching rules.
- **FR-002**: Without `--allow-imbalance-adjustment`, an `AMOUNT_MISMATCH` row MUST never be
  written; `--apply` without the flag MUST behave exactly as `specs/002-mvp-import-reconcile`
  FR-011 — any resulting account-level reconciliation mismatch blocks `--apply` with no change
  to the book, unless `specs/005-skip-unreconciled-accounts`'s `--skip-unreconciled-accounts`
  is also given, in which case that account's rows (including any correction this flag would
  otherwise make) are excluded from the write instead of blocking the whole run, per that
  spec's own FR-001. The row is still reported per FR-009 regardless of either flag.
- **FR-003**: With `--allow-imbalance-adjustment`, `--apply` MUST resolve every
  `AMOUNT_MISMATCH` row from the run, with no further per-row naming.
- **FR-004**: Resolving one `AMOUNT_MISMATCH` row MUST: (a) correct the matched existing
  split's amount to the incoming row's amount; (b) add exactly one new split to that same
  transaction, in an Imbalance account, for whatever amount keeps the transaction's splits
  summing to zero; (c) never write the incoming row as its own separate transaction.
- **FR-005**: The new Imbalance split's memo MUST mark it as needing manual review and MUST
  name the old and new amount (e.g. "Import adjustment - needs review: corrected from <old>
  to <new>").
- **FR-006**: A split already carrying an `online_id` MUST NOT be an `AMOUNT_MISMATCH`
  candidate.
- **FR-007**: Every correction MUST be traceable to the import batch that produced it, exactly
  as every other write this tool makes.
- **FR-008**: Correcting a split and adding its Imbalance split MUST follow every write
  safeguard that already applies to a normal import: the book is backed up first, the
  replacement is atomic, no other existing transaction or split is touched, and a failed run
  leaves the book untouched.
- **FR-009**: The dry-run preview MUST report every `AMOUNT_MISMATCH` candidate — account, old
  amount, new amount, source file and line, date and narrative — before the user decides
  whether to add `--apply --allow-imbalance-adjustment`.
- **FR-010**: A successful apply that corrected one or more splits MUST name, in its final
  summary output, every corrected account with its old and new amount, in addition to the
  normal count of transactions written.
- **FR-011**: Post-write reconciliation (checked again after writing, per `specs/
  002-mvp-import-reconcile` D-005) MUST run exactly as it does today, now reflecting any
  corrected splits; a mismatch still found at that point is reported as a failed run, with
  every write made in the run — new transactions and corrections alike — left in place. When
  `specs/005-skip-unreconciled-accounts`'s `--skip-unreconciled-accounts` is given, an account
  already excluded from this run's write MUST NOT be re-checked here: its mismatch was never
  something this run attempted to resolve, so it cannot fail a post-write check it was
  deliberately kept out of.
- **FR-012**: `--allow-imbalance-adjustment` MUST have no observable effect on a run with no
  `AMOUNT_MISMATCH` candidates.

### Key Entities

![Conceptual class diagram of the split-correction entities](diagrams/class-domain.svg)

*Conceptual class diagram: an amount correction belongs to one `AMOUNT_MISMATCH`
`DuplicateResult`, corrects one matched existing split, adds one new Imbalance split to the
same transaction, and is traceable to the run's import batch. Source:
[`diagrams/class-domain.puml`](diagrams/class-domain.puml).*

- **Amount correction**: resolves one `AMOUNT_MISMATCH` incoming row by rewriting its matched
  existing split's amount to the incoming row's amount and adding one new, review-flagged
  split in an Imbalance account to the same transaction. Traceable to the run's import batch.
  Never touches any other existing transaction, split or field.

## Success Criteria

### Measurable Outcomes

- **SC-001**: A user whose import is blocked purely by an identifiable wrong-amount entry can
  complete the import in the same run by adding one flag, with no manual GnuCash editing
  beforehand.
- **SC-002**: Every correction a run makes is identifiable, from the tool's own output alone,
  by account and old/new amount, without opening GnuCash.
- **SC-003**: Without the new flag, every existing test and documented behaviour of `import
  --apply` and `duplicate.py`'s classification tiers from `specs/002-mvp-import-reconcile`
  continues to pass unchanged.
- **SC-004**: No corrected split or its transaction has any field other than the corrected
  amount changed, and no other existing transaction or split in the book changes at all.

## Assumptions

- The book already has (or the run fails outright, as an unrelated missing-account error) an
  Imbalance account for each currency this feature needs to post a correction's offsetting
  split to, consistent with how a normal new-row write already requires one (`specs/
  002-mvp-import-reconcile` FR-016).
- "Correction" means exactly one existing split corrected and one new split added per
  identified `AMOUNT_MISMATCH` row; the feature does not attempt to resolve a reconciliation
  gap that no incoming row's date and description can be matched against.
- The `reconcile` command and `reconcile.py`'s per-account math are unaffected by this
  feature: a correction changes what the book already contains before reconciliation runs, so
  reconciliation itself needs no new logic, only a possibly different result.
- The `--accept-possible-duplicate` mechanism is unrelated: `AMOUNT_MISMATCH` is a distinct
  classification from `POSSIBLE_DUPLICATE`, and `--allow-imbalance-adjustment` is a run-level
  flag, not a per-row acceptance.
