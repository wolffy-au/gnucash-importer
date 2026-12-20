# Feature Specification: Transfer Pairing and Categorisation Rules

**Feature Branch**: `004-transfers-and-rules`

**Created**: 2026-12-20

**Status**: Draft

**Input**: User description: "read @wiki/ for context and gh issues #16 and #17, and create a feature to close both"

**Closes**: [#16 Categorise transactions with explicit rules](https://github.com/wolffy-au/gnucash-importer/issues/16),
[#17 Pair transfers between own accounts](https://github.com/wolffy-au/gnucash-importer/issues/17)

## Clarifications

### Session 2026-12-20

- Q: How wide should the pairing window be, in days, for two rows to count as the same transfer? → A: 3 days (matches the existing `POSSIBLE_DUPLICATE_DAYS` tolerance).
- Q: What kind of pattern should a categorisation rule use to match a transaction's description? → A: Case-insensitive substring.
- Q: Must a transfer's two legs be for exactly equal and opposite amounts, or should a small difference (e.g. a transfer fee) still count as a match? → A: Exactly equal and opposite; no tolerance.
- Q: Where should the rules file live and in what format? → A: TOML, with its path given the same way as the formats file.

## User Scenarios & Testing *(mandatory)*

![Use case diagram: transfer pairing and categorisation rules as extensions of import](diagrams/use-cases.svg)

*Transfer pairing and categorisation rules both extend the existing `import` use case; each
falls back to posting against `Imbalance` when it has nothing conclusive to offer. Source:
[`diagrams/use-cases.puml`](diagrams/use-cases.puml).*

### User Story 1 - Transfers between my own accounts post as one transaction (Priority: P1)

A user imports a bank export that includes a transfer they made between two of their own
accounts (for example, moving money from a everyday account to a savings account). Today each
side of that transfer is imported separately against the `Imbalance` account, so the user has to
find and reconcile both halves by hand. Instead, the importer recognises that the two rows are
opposite sides of the same movement of money and writes them as a single transaction between the
user's two real accounts.

**Why this priority**: This removes the most tedious manual cleanup step after every import, and
is the issue reporters ranked first (#17). It also reduces the number of transactions that would
otherwise need a categorisation rule at all.

**Independent Test**: Import an export containing one matched pair of opposite-amount rows across
two of the user's mapped accounts, within 3 days of each other, and confirm the dry run
reports one paired transfer instead of two `Imbalance` entries; applying writes one transaction
with a split in each of the two real accounts.

**Acceptance Scenarios**:

1. **Given** an export with a row of `-50.00` in account A and a row of `+50.00` in account B
   within the pairing window, **When** the user runs `import` (with or without `--apply`),
   **Then** the two rows are reported and written as a single transfer transaction between A and
   B, not as two separate transactions against `Imbalance`.
2. **Given** an export with more than one row in either account that could equally match as the
   other side of a transfer (same amount, within the window), **When** the user runs `import`,
   **Then** the ambiguous rows are reported as unresolved and are not paired automatically; they
   are left to be imported individually as before.
3. **Given** a transfer whose other leg was already written to the book by an earlier import,
   **When** the user imports the export containing the remaining leg, **Then** the importer does
   not write the earlier leg again and does not create a second transaction for the already-paired
   side.
4. **Given** a row with no opposite match in any other mapped account within the window, **When**
   the user runs `import`, **Then** that row is imported exactly as it is today (through
   categorisation rules, if any match, and otherwise `Imbalance`).

![State machine: one transfer candidate row's lifecycle](diagrams/state-transfer-candidate.svg)

*Every candidate row ends up Written, Skipped (its pair's leg was already in the book) or falling
through to be imported individually — never guessed. Source:
[`diagrams/state-transfer-candidate.puml`](diagrams/state-transfer-candidate.puml).*

![Object diagram: a worked synthetic transfer-pair example](diagrams/object-transfer-pair-example.svg)

*A synthetic `-50.00` / `+50.00` pair, a day apart, written as one transaction with a split
in each real account. Source:
[`diagrams/object-transfer-pair-example.puml`](diagrams/object-transfer-pair-example.puml).*

![Timing diagram: the transfer pairing window](diagrams/timing-pairing-window.svg)

*The two legs of a transfer must fall within 3 days of each other, the same window already used
for possible-duplicate matching; outside it they are not considered a pair. Source:
[`diagrams/timing-pairing-window.puml`](diagrams/timing-pairing-window.puml).*

---

### User Story 2 - Transactions post to the right account via explicit rules (Priority: P2)

A user has recurring transactions — a specific grocery store, a utility bill, a subscription —
that they already know should post to a particular GnuCash account rather than sitting in
`Imbalance` to be sorted by hand every time. They maintain a personal list of rules ("if the
description contains X, use account Y") and want the importer to apply those rules automatically
during every import, while leaving anything no rule recognises exactly as it is today.

**Why this priority**: This is the other half of eliminating routine `Imbalance` cleanup, and is
independently valuable without transfer pairing — it does not depend on User Story 1 and can ship
on its own.

**Independent Test**: Create a rules file with one rule matching a transaction description in a
sample export, run `import` without `--apply`, and confirm the dry run shows that transaction
routed to the rule's account with the rule identified; transactions matching no rule are reported
unchanged, going to `Imbalance` as before.

**Acceptance Scenarios**:

1. **Given** a rules file with a rule whose pattern matches an incoming transaction's description,
   **When** the user runs `import` (with or without `--apply`), **Then** that transaction is
   reported (and, on `--apply`, written) posted to the rule's account instead of `Imbalance`, and
   the dry-run output names which rule matched.
2. **Given** a rules file where more than one rule's pattern matches the same transaction, **When**
   the user runs `import`, **Then** exactly one rule wins and the same rule wins every time the
   same input is imported again.
3. **Given** a rules file containing a rule that names an account not present in the book, or
   that names a placeholder account, **When** the user runs `import` (with or without `--apply`),
   **Then** the run is reported as a data error naming the offending rule and account, and nothing
   is written.
4. **Given** a rules file and an export where some rows match a rule and others do not, **When**
   the user runs `import`, **Then** the import summary reports how many rows had no matching rule
   (and so went to `Imbalance`), in addition to today's per-account summary.
5. **Given** no rules file is configured, **When** the user runs `import`, **Then** behaviour is
   unchanged from today: every row goes to `Imbalance` unless paired as a transfer (User Story 1).

![Object diagram: a worked synthetic rule-match example](diagrams/object-rule-match-example.svg)

*Two rules can match the same description; the first one in file order wins, every time the
same input is imported. Source:
[`diagrams/object-rule-match-example.puml`](diagrams/object-rule-match-example.puml).*

![Sequence diagram: one import run with pairing and rules in effect](diagrams/sequence-import-with-pairing-and-rules.svg)

*Rule targets are validated up front; pairing runs before rule matching, and the preview always
names every pair, ambiguity and rule match before any write. Source:
[`diagrams/sequence-import-with-pairing-and-rules.puml`](diagrams/sequence-import-with-pairing-and-rules.puml).*

---

### Edge Cases

- A row that matches both a transfer pairing candidate and a categorisation rule: transfer
  pairing takes priority, since a transfer is not an expense or income category (see Assumptions).
- A rule's pattern matches the description of one leg of a transfer pair: the transfer pairing
  (User Story 1) still takes priority for that leg.
- Two transactions in the same account, same day, same amount, each genuinely a separate transfer
  to the same counter-account: each must still be matched count-aware (one incoming row consumes
  at most one opposite-side candidate), consistent with existing count-aware duplicate detection.
- A transfer's two legs appear in two different export files passed to the same `import` run, or
  in two separate `import` runs on different days: both must be detected, including the
  already-imported case (Acceptance Scenario 3 above).
- One leg of what looks like a transfer is in an account the user has not mapped to a GnuCash
  account (e.g. an external account): it is not treated as a pairable transfer and falls through to
  categorisation rules / `Imbalance` as today.
- The rules file is missing, empty, or fails to parse: the importer reports the problem and
  proceeds as if no rules were configured, OR refuses the run — see FR-015.
- A rule pattern matches no transaction in a given run: no error; it simply does not apply that
  run.

![Activity diagram: per-row posting decision](diagrams/activity-row-routing.svg)

*Every row is checked for an unambiguous transfer pair first; only rows left over are matched
against the rules file, and anything still unmatched goes to `Imbalance` as it does today.
Source: [`diagrams/activity-row-routing.puml`](diagrams/activity-row-routing.puml).*

## Requirements *(mandatory)*

### Functional Requirements

**Transfer pairing**

- **FR-001**: The system MUST detect, among the rows that would otherwise be imported, pairs of
  rows with exactly opposite amounts (one negative, one positive, equal in magnitude with no
  tolerance) in two different accounts that are both mapped to GnuCash accounts, where the two
  rows' dates fall within 3 days of each other.
- **FR-002**: When exactly one unambiguous opposite-side candidate exists for a row, the system
  MUST write the pair as a single transaction with one split in each of the two real accounts,
  instead of two separate transactions against `Imbalance`.
- **FR-003**: When more than one row could equally serve as the opposite side of a candidate
  transfer (same amount, within the window, in an eligible account), the system MUST NOT guess;
  it MUST report all such rows as ambiguous and import each individually (via categorisation
  rules, if any apply, and otherwise `Imbalance`), exactly as if pairing had not been attempted
  for them.
- **FR-004**: The system MUST treat each row as available to pair at most once, consistent with
  the existing count-aware approach to duplicate detection, so that two coincidentally identical
  transfers are not conflated.
- **FR-005**: The system MUST recognise when one leg of a transfer is already present in the book
  (written by an earlier import) and MUST NOT write that leg again; only the new leg, if any, may
  be written, and never as a second freestanding transaction duplicating the pair.
- **FR-006**: The system MUST report, in the dry-run preview, every pair it intends to write, and
  every row it considered as a transfer candidate but left ambiguous or unpaired, in each case
  naming the two accounts and rows involved.
- **FR-007**: A row with no eligible opposite-side candidate MUST be imported exactly as it would
  be without transfer pairing in effect.

**Categorisation rules**

- **FR-008**: The system MUST support a user-maintained TOML rules file, external to the codebase
  and excluded from version control, whose path is supplied the same way the existing formats
  file's path is, mapping transaction description patterns to target GnuCash accounts.
- **FR-008a**: A rule's pattern MUST match a transaction's description as a case-insensitive
  substring: the rule applies whenever its pattern text appears anywhere in the description,
  regardless of case.
- **FR-009**: The system MUST validate every rule's target account against the book before any
  row is categorised, and MUST treat a rule naming an account absent from the book, or a
  placeholder account, as a data error that is reported and blocks the entire run (nothing is
  written) rather than being silently skipped.
- **FR-010**: During `import`, for every row not already claimed by transfer pairing (User Story
  1), the system MUST apply the rules file and, when a rule's pattern matches that row's
  description, post the row to the rule's target account instead of `Imbalance`.
- **FR-011**: When more than one rule matches the same row, the system MUST resolve the conflict
  deterministically (the same input always yields the same chosen rule) rather than arbitrarily
  or by chance ordering.
- **FR-012**: A row matching no rule MUST be imported exactly as it would be without a rules file
  in effect (posted to `Imbalance`).
- **FR-013**: The dry-run preview MUST name, for every row a rule matched, which rule matched it
  and which account it chose.
- **FR-014**: The import summary MUST report the count of rows that matched no rule (and so went
  to `Imbalance`), in addition to the existing per-account figures.
- **FR-015**: A rules file that is present but fails to parse (malformed content) MUST be reported
  as a data error that blocks the run, the same way an invalid formats file does today; a rules
  file that is simply absent MUST be treated as "no rules configured" and never blocks a run.
- **FR-016**: Running `import` with no rules file configured, or with transfer pairing finding no
  candidates, MUST behave exactly as it does before this feature: unmatched rows go to
  `Imbalance`.
- **FR-017**: Account numbers and other sensitive values MUST continue to appear only by their
  last 4 digits in every rule-related and transfer-related message, consistent with existing
  output.

### Key Entities *(include if feature involves data)*

- **Transfer Pair**: two incoming rows, in different mapped accounts, with opposite amounts and
  dates within the pairing window, destined to become one transaction with two splits instead of
  two `Imbalance` transactions.
- **Transfer Candidate / Ambiguity Report**: the record of which rows were considered for pairing,
  which were paired, and which were left ambiguous or unpaired, surfaced in the dry-run preview.
- **Category Rule**: one entry in the rules file — a case-insensitive substring pattern and the
  GnuCash account it routes matching rows to.
- **Rules File**: the user-owned, git-ignored TOML file of Category Rules, path supplied the same
  way as the formats file's, with file order as the tiebreaker that makes the outcome predictable
  when several rules match one row.
- **Categorisation Outcome**: per row, which rule (if any) matched and which account the row was
  posted to, including the "no rule matched" case, used for both the preview and the summary
  count of uncategorised rows.

![Conceptual class diagram: the transfer pairing and categorisation rules entities](diagrams/class-domain.svg)

*Source: [`diagrams/class-domain.puml`](diagrams/class-domain.puml).*

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Every transfer between two of the user's own mapped accounts that has an
  unambiguous opposite-amount match within the pairing window is imported as a single transaction,
  not as two `Imbalance` entries.
- **SC-002**: No transfer is ever paired automatically when more than one equally valid match
  exists; every such case is surfaced to the user instead of being guessed.
- **SC-003**: Re-importing an export after one leg of a transfer has already been written never
  produces a duplicate transaction for that transfer.
- **SC-004**: A user can add or change a categorisation rule and see, on the very next dry run,
  which transactions it affects and which account they would post to, without modifying any code.
- **SC-005**: Every import run reports how many transactions were left uncategorised (no matching
  rule, no transfer pair), so the user always knows how much manual cleanup remains.
- **SC-006**: A rules file naming a missing or placeholder account is caught before anything is
  written, every time, rather than surfacing only after a write.

## Assumptions

- Transfer pairing runs before categorisation rules are applied to a row: once a row is claimed
  by a transfer pair, no categorisation rule is considered for it. This avoids a transfer being
  miscategorised as an ordinary expense or income line.
- When several rules match the same row, the rules file's own order is the tiebreaker (the first
  matching rule in file order wins), since this is simple to predict, explain and reorder, and the
  issue only requires predictability, not a specific algorithm.
- Both features are independent of each other in the pipeline except for the ordering above:
  either can be implemented, tested and demonstrated without the other, matching their separate
  GitHub issues.
- Transfer pairing and categorisation rules both apply only within `import` (and therefore
  `reconcile`, which reuses `import`'s classification), not `read`, consistent with `read` never
  changing how rows would be written.

## UML Diagram Coverage

The feature follows the repository practice in `specs/TECHNICAL.md` and considers all 14 UML
types below.

| UML type | Status | Decision |
|---|---|---|
| Use case | [Used](diagrams/use-cases.puml) | Both features as `<<include>>`/`<<extend>>` of the existing `import` use case, each falling back to `Imbalance`. |
| Activity | [Used](diagrams/activity-row-routing.puml) | The per-row decision flow: pairing check, then rule match, then `Imbalance` fallback. |
| State machine | [Used](diagrams/state-transfer-candidate.puml) | One transfer candidate row's lifecycle — Paired, Ambiguous, AlreadyInBook or Unpaired. |
| Timing | [Used](diagrams/timing-pairing-window.puml) | A new timing concern: the 3-day window within which two rows' dates may be paired. |
| Sequence | [Used](diagrams/sequence-import-with-pairing-and-rules.puml) | How one `import` run orders rule validation, pairing, rule matching and the write. |
| Class (conceptual) | [Used](diagrams/class-domain.puml) | Transfer Pair, Category Rule, Rules File and Categorisation Outcome and their relationships. |
| Object | [Used](diagrams/object-transfer-pair-example.puml), [Used](diagrams/object-rule-match-example.puml) | A worked synthetic example for each user story. |
| Communication | Not used | Adds no information beyond the sequence diagram. |
| Interaction overview | Not used | Adds no information beyond the activity/sequence diagrams. |
| Composite structure | Not used | The CLI is a single local process. |
| Deployment | Not used | No deployed services or runtime nodes. |
| Component | Deferred to plan | New module boundaries (pairing, rules matching) are a design decision for `plan.md`, not the spec. |
| Package | Deferred to plan | Follows from the component decision above. |
| Profile | Not used | No custom UML stereotypes are needed. |

Diagrams for this feature are stored in `specs/004-transfers-and-rules/diagrams/`.
