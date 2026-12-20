# Data Model: Transfer Pairing and Categorisation Rules

Design-level types this feature adds or extends. `spec.md`'s Key Entities section is the
conceptual version of these; this is the one `tasks.md` and the implementation work from.

## New types (`models.py`)

### `CategoryRule`

One rule from the rules file, resolved against the book (research.md D-003).

| Field | Type | Notes |
|---|---|---|
| `pattern` | `str` | Case-insensitive substring to match against a row's `narrative` (D-004). |
| `target_account` | `BookAccount` | Resolved, non-placeholder account this rule posts to. |

### `RuleSet` (`rules.py`, not a `models.py` dataclass)

Thin wrapper around the validated, ordered rule list `validate_rules()` returns — the thing
`cli.py` actually calls `.match()` on. Not a model: it holds behaviour (matching), not just
data, the same way `FormatRegistry` (`parsers/formats.py`) wraps `ExportFormat` rather than
being one itself.

| Member | Type | Notes |
|---|---|---|
| `rules` | `tuple[CategoryRule, ...]` | Set once, from `validate_rules()`'s return value; file order preserved. |
| `match(narrative: str)` | `-> CategoryRule \| None` | First rule (in file order) whose `pattern` is a case-insensitive substring of `narrative`; `None` if none match (D-004, FR-011, FR-012). |

### `CategorisationOutcome`

What happened when the rules file was applied to one row not already claimed by transfer
pairing (FR-010..FR-014).

| Field | Type | Notes |
|---|---|---|
| `row` | `ImportedTransaction` | The row this outcome is for. |
| `matched_rule` | `CategoryRule \| None` | `None` means no rule matched (FR-012). |
| `target_account_guid` | `str` | The rule's account guid, or the book's Imbalance guid when `matched_rule` is `None`. |

### `TransferPair`

Two rows recognised as the two legs of one transfer (FR-001, FR-002).

| Field | Type | Notes |
|---|---|---|
| `row_a` | `ImportedTransaction` | One leg. |
| `row_b` | `ImportedTransaction` | The other leg; opposite sign, equal magnitude, different account, date within 3 days. |

### `TransferPairingResult`

The outcome of running `transfer.find_transfer_pairs()` over one run's `NEW` rows (FR-003,
FR-006, FR-007).

| Field | Type | Notes |
|---|---|---|
| `pairs` | `tuple[TransferPair, ...]` | Every unambiguous pair found. |
| `ambiguous` | `tuple[ImportedTransaction, ...]` | Rows with more than one equally valid candidate (FR-003); never paired. |

Rows in neither `pairs` nor `ambiguous` are unpaired (FR-007) and fall through to
categorisation rules / `Imbalance` unchanged.

### `RulesFileError` (`errors.py`)

A `DataError` subclass, parallel to `FormatsFileError`, raised when the rules file fails to
parse (FR-015) or names a missing/placeholder account (FR-009). Carries the file path and the
collected `Problem`s, rendered the same `file:line: field: message` way as every other data
error (`errors.py`'s existing `Problem` convention).

## Extended types

### `ImportBatch` (extends `specs/002-mvp-import-reconcile`'s type, already extended once by `specs/003-imbalance-adjustment`)

Two new fields, following the precedent `corrections` already set:

| Field | Type | Notes |
|---|---|---|
| `transfer_pairs` | `tuple[TransferPair, ...]` | Default `()`. Pairs written this run. |
| `categorisations` | `tuple[CategorisationOutcome, ...]` | Default `()`. Every non-paired row's outcome, matched or not — the source for FR-014's uncategorised count. |

## Design-level class diagram

![Design-level class diagram: new and extended models](diagrams/class-data-model.svg)

*Source: [`diagrams/class-data-model.puml`](diagrams/class-data-model.puml).*

## State and lifecycle

`spec.md`'s state machine (`diagrams/state-transfer-candidate.puml`, embedded in `spec.md`) and
activity diagram (`diagrams/activity-row-routing.puml`) already describe the behavioural
lifecycle these types implement; no new state is introduced at the design level beyond what
`TransferPairingResult.pairs` / `.ambiguous` and `CategorisationOutcome.matched_rule` directly
represent.

## Validation rules

- **FR-001 / no tolerance**: `transfer.find_transfer_pairs()` only ever proposes a `TransferPair`
  when `row_a.amount == -row_b.amount` exactly, `row_a.account != row_b.account`, both
  accounts are mapped, and `abs((row_a.date - row_b.date).days) <= 3`.
- **FR-003**: more than one row satisfying the above for the same candidate puts *all* of them
  into `ambiguous`, never into `pairs` — count-aware, same spirit as `duplicate.py`'s "consume
  at most once" rule (research.md D-002).
- **FR-009**: `validate_rules()` resolves every `CategoryRule.target_account` eagerly, at load
  time, not at match time; any failure raises `RulesFileError` before any row is categorised or
  written.
- **FR-011**: `RuleSet.match()` iterates rules in file order and returns the first match — file
  order is the sole, explicit tiebreaker (D-004).
