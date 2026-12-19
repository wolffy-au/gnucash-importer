# Feature Specification: Opt-In Imbalance Adjustment on Reconciliation Mismatch

**Feature Branch**: `feature/003-imbalance-adjustment`

**Created**: 2026-12-19

**Status**: Draft

**Input**: User description: "When `import --apply` would introduce a reconciliation mismatch,
let the user explicitly opt in (rather than being blocked outright) to the tool posting an
adjusting transaction to Imbalance for the introduced difference, clearly flagged for manual
review later, instead of refusing to write."

## Issue Traceability

| Source | Scope |
|---|---|
| Constitution v1.1.0 amendment | Adds the opt-in escape hatch to Principle VII (Financial Data Accuracy); this spec implements it. |
| `specs/002-mvp-import-reconcile` FR-011 | The default-blocking behaviour this feature adds an opt-in alternative to, without changing the default. |

## Clarifications

### Session 2026-12-19

- Q: Should posting the adjustment be the new default for `--apply`, or an explicit opt-in flag?
  → A: Explicit opt-in flag (`--allow-imbalance-adjustment`); without it, behaviour is unchanged
  from `specs/002-mvp-import-reconcile` (a mismatch blocks `--apply`).
- Q: How should an adjustment be surfaced so the user can find and fix the real cause later?
  → A: A clearly worded transaction description, plus a prominent line in both the dry-run
  preview and the post-apply success output.
- Q: Should this be specified by editing `specs/002-mvp-import-reconcile/spec.md` in place?
  → A: No; the constitution amendment's sync note calls for a separate follow-on feature spec,
  since 002 already shipped and is the record of what the MVP decided.

## User Scenarios & Testing

![Use case diagram: opt-in imbalance adjustment](diagrams/use-cases.svg)

*Use cases: `--allow-imbalance-adjustment` extends a normal apply only when it would
otherwise be refused for a blocking mismatch; it includes posting the adjustment and
reporting it. Source: [`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Opt in to an adjusted import instead of being blocked (Priority: P1)

A user whose proposed import would introduce a reconciliation mismatch in one or more
accounts can choose, per run, to proceed anyway: the tool writes the normal new rows and adds
one adjusting transaction per still-mismatched account so the book's closing balance agrees
with the bank's, instead of refusing to write anything.

**Why this priority**: This is the entire feature; without it the flag does nothing.

**Independent Test**: Run the same import twice against a book with a known mismatch, once
without and once with `--allow-imbalance-adjustment`. The first run writes nothing and exits
with the existing reconciliation-failure code. The second writes the new rows plus one
adjusting transaction per mismatched account, and the account's closing balance now agrees
with the bank's.

**Acceptance Scenarios**:

1. **Given** an import that would introduce a mismatch in one account, **When** `--apply` runs
   without `--allow-imbalance-adjustment`, **Then** the book is unchanged and the run fails
   exactly as it does today (FR-011 of `specs/002-mvp-import-reconcile`).
2. **Given** the same import, **When** `--apply --allow-imbalance-adjustment` runs, **Then**
   the new rows are written, one adjusting transaction is written for that account for exactly
   the introduced difference, and post-write reconciliation for that account agrees.
3. **Given** several mapped accounts and only some of them mismatched, **When**
   `--allow-imbalance-adjustment` is used, **Then** only the mismatched accounts receive an
   adjusting transaction; agreeing accounts are untouched beyond their normal new rows.
4. **Given** no account is mismatched, **When** `--allow-imbalance-adjustment` is passed anyway,
   **Then** it has no effect: no adjusting transaction is written and output is unchanged from
   running without the flag.

![Activity diagram: apply with the opt-in imbalance adjustment](diagrams/activity-adjusted-apply.svg)

*Activity: a mismatch without the flag still refuses apply exactly as spec 002 does; with the
flag, new rows are written, then one adjusting transaction per still-mismatched,
available-reconciliation account, then post-write reconciliation runs again. Source:
[`diagrams/activity-adjusted-apply.puml`](diagrams/activity-adjusted-apply.puml).*

![State machine: one account's reconciliation outcome](diagrams/state-reconciliation-outcome.svg)

*State machine: Agree and Unavailable are unaffected by the flag; a Mismatched account either
blocks (no flag) or moves through Adjusting to AdjustmentWritten (flag given), which then
settles to Agree or, on a post-write race, PostWriteFailed. Source:
[`diagrams/state-reconciliation-outcome.puml`](diagrams/state-reconciliation-outcome.puml).*

---

### User Story 2 - Find and fix the real cause later (Priority: P1)

A user who accepted an adjustment can later find it in GnuCash and in the tool's own output,
and understand that it is a stand-in the tool created, not a real bank transaction, so they
can investigate and correct the underlying data problem.

**Why this priority**: An adjustment that cannot be found again just hides a discrepancy,
which is exactly what Principle VI (Non-Destructive Changes) and Principle VII (Financial
Data Accuracy) exist to prevent.

**Independent Test**: After an adjusted apply, grep the run's stdout for the account name and
amount, and open the book to confirm the adjusting transaction's description names it as an
import adjustment needing review and carries the same import-batch identifier as the run's
other new transactions.

**Acceptance Scenarios**:

1. **Given** a dry-run preview (no `--apply`) where `--allow-imbalance-adjustment` would
   produce an adjustment, **When** the preview's reconciliation section is printed, **Then**
   the account, the amount and the fact that an adjustment would be posted are shown before
   the user decides whether to add `--apply`.
2. **Given** a successful adjusted apply, **When** the run's final summary line is printed,
   **Then** it names every account that received an adjusting transaction and its amount, in
   addition to the normal "Wrote N transaction(s)" count.
3. **Given** a written adjusting transaction, **When** it is inspected in GnuCash or read back
   by the tool, **Then** its description clearly marks it as an import adjustment needing
   manual review, it carries the same import-batch identifier as the run's other new
   transactions, and it never modifies or removes any existing transaction.

![Sequence diagram: an apply run with the adjustment flag](diagrams/sequence-adjusted-apply.svg)

*Sequence: the adjustment path shares the normal write and post-write reconciliation steps
from spec 002; it only adds the per-account adjusting-transaction writes and the final
naming of every adjusted account and amount. Source:
[`diagrams/sequence-adjusted-apply.puml`](diagrams/sequence-adjusted-apply.puml).*

![Object diagram: one mismatched account adjusted, worked example](diagrams/object-adjustment-example.svg)

*Object diagram: synthetic before/after reconciliation results around one adjusting
transaction, showing the amount, offsetting Imbalance split and review-flagging description
that make the account findable later. Source:
[`diagrams/object-adjustment-example.puml`](diagrams/object-adjustment-example.puml).*

---

### Edge Cases

- What happens when the introduced difference for an account is zero only because two
  mismatches of opposite sign cancel? The account is not mismatched (status AGREE), so no
  adjustment is posted for it, consistent with today's `difference == 0` check.
- What happens when `--allow-imbalance-adjustment` is given but the book has no Imbalance
  account for the transaction's currency? The run fails before writing anything, the same way
  a missing Imbalance account already fails a normal new-row write today.
- What happens when post-write reconciliation (checked again after writing) still finds a
  mismatch, adjustments included? The run reports failure in place per `specs/
  002-mvp-import-reconcile`'s existing post-write-mismatch decision (D-005); it does not retry
  with a second adjustment and does not roll back.
- What happens on an account whose reconciliation is `UNAVAILABLE` (no balance column)? No
  adjustment can be computed or posted; behaviour is unchanged from today.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | The opt-in flag as an `<<extend>>` of apply, FR-001, FR-002. |
| Activity | [Used](diagrams/activity-adjusted-apply.puml) | Block-vs-adjust branch and the per-account adjustment loop, FR-001..FR-009. |
| State machine | [Used](diagrams/state-reconciliation-outcome.puml) | Per-account reconciliation outcome with the new Adjusting/AdjustmentWritten states, FR-002, FR-010, FR-011. |
| Timing | Not used | Spec 002's `timing-balance-window.puml` already covers the export-window timing this feature reuses unchanged; nothing new to time. |
| Sequence | [Used](diagrams/sequence-adjusted-apply.puml) | Where the adjustment writes and the final naming fit around spec 002's existing apply sequence. |
| Class (conceptual) | [Used](diagrams/class-domain.puml) | The new Imbalance adjustment entity and its relationships, FR-003, FR-005, FR-010. |
| Object | [Used](diagrams/object-adjustment-example.puml) | A worked synthetic before/after example of one adjusted account. |
| Communication | Not used | Adds no information beyond the sequence diagram. |
| Interaction overview | Not used | Adds no information beyond the activity/sequence diagrams. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | Not used | No new module boundary; the change lives inside the existing `cli`/`reconcile`/`import_write` modules (left to `plan.md` if it warrants one). |
| Package | Not used | No new source package. |
| Profile | Not used | No custom UML stereotypes are needed. |

Diagrams for this feature are stored in `specs/003-imbalance-adjustment/diagrams/`.

## Requirements

### Functional Requirements

- **FR-001**: `import --apply` MUST accept a new `--allow-imbalance-adjustment` flag. Without
  it, behaviour MUST be unchanged from `specs/002-mvp-import-reconcile` FR-011: any mismatch
  the proposed import introduces blocks `--apply` with a non-zero exit code and no write.
- **FR-002**: With `--allow-imbalance-adjustment`, an account whose `introduced_difference` is
  non-zero MUST no longer block `--apply`. Instead, after the account's new rows are written,
  the tool MUST write one additional adjusting transaction for that account.
- **FR-003**: Each adjusting transaction MUST have exactly two splits: one in the mismatched
  account for the amount that makes its closing book balance equal the bank's closing balance,
  and one offsetting split in an Imbalance account, dated at the export's final date for that
  account.
- **FR-004**: An adjusting transaction's description MUST clearly mark it as needing manual
  review and MUST state the account and the adjustment amount (e.g. "Import adjustment - needs
  review: reconciliation mismatch of <amount>").
- **FR-005**: An adjusting transaction MUST be traceable to the same import batch as the rest
  of the run's written transactions, exactly as every other row this tool writes already is
  (`specs/002-mvp-import-reconcile` FR-014 and its import-batch mechanism).
- **FR-006**: Writing an adjusting transaction MUST follow every write safeguard that already
  applies to a normal import: the book is backed up first, no existing transaction is
  modified, and a failed run leaves the book untouched.
- **FR-007**: The dry-run preview MUST report, for each account that would receive an
  adjustment if `--allow-imbalance-adjustment` were used, the account and the adjustment
  amount, before the user decides whether to add `--apply`.
- **FR-008**: A successful apply that wrote one or more adjusting transactions MUST name, in
  its final summary output, every account adjusted and the amount, in addition to the count of
  transactions written.
- **FR-009**: Post-write reconciliation (checked again after writing, per `specs/
  002-mvp-import-reconcile` D-005) MUST run exactly as it does today, now additionally
  accounting for any adjusting transactions just written; a mismatch found at that point is
  still reported as a failed run with the writes left in place.
- **FR-010**: An account with reconciliation status `UNAVAILABLE` MUST never receive an
  adjusting transaction, since no difference can be computed for it.
- **FR-011**: `--allow-imbalance-adjustment` MUST have no observable effect on a run in which
  no account is mismatched.

### Key Entities

![Conceptual class diagram of the imbalance-adjustment entities](diagrams/class-domain.svg)

*Conceptual class diagram: an imbalance adjustment belongs to a mismatched reconciliation
result (only when the flag is given) and to the run's import batch, and it adjusts exactly
one account. Source: [`diagrams/class-domain.puml`](diagrams/class-domain.puml).*

- **Imbalance adjustment**: a tool-written transaction with two splits (the mismatched
  account and an Imbalance account) that closes the gap between the book-plus-new-rows balance
  and the bank's reported closing balance for one account in one run. Carries the same
  import-batch identifier as the run's other new transactions and a review-flagging
  description. Never replaces or alters any existing transaction.

## Success Criteria

### Measurable Outcomes

- **SC-001**: A user whose import is blocked purely by a reconciliation mismatch can complete
  the import in the same run by adding one flag, with no manual GnuCash editing beforehand.
- **SC-002**: Every adjusting transaction a run writes is identifiable, from the tool's own
  output alone, by account and amount, without opening GnuCash.
- **SC-003**: Without the new flag, every existing test and documented behaviour of `import
  --apply` from `specs/002-mvp-import-reconcile` continues to pass unchanged.

## Assumptions

- The book already has (or the run fails outright, as an unrelated missing-account error) an
  Imbalance account for each currency this feature needs to post an adjustment to, consistent
  with how a normal new-row write already requires one (`specs/002-mvp-import-reconcile`
  FR-016).
- "Adjustment" means exactly one transaction per mismatched account per run; the feature does
  not attempt to apportion the difference across individual incoming rows or guess which
  specific transaction caused it.
- The `reconcile` command and duplicate detection are out of scope; this feature only changes
  what `import --apply` does when it would otherwise block on FR-011.
