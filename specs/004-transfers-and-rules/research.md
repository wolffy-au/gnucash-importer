# Research: Transfer Pairing and Categorisation Rules

All four `[NEEDS CLARIFICATION]`-shaped questions (pairing window, amount tolerance, rule
pattern syntax, rules file format) were already resolved in `spec.md`'s Clarifications
session (2026-12-20); this file covers the implementation-level decisions `/speckit-clarify`
does not reach.

## D-001: Transfer pairing never re-reads the book; "already in book" is duplicate.py's job

**Decision**: `transfer.py`'s pairing function only ever sees rows `duplicate.py` has already
classified `NEW` for the current run. It performs no book access of its own.

**Rationale**: Acceptance Scenario 3 ("a transfer whose other leg was already written to the
book by an earlier import") is already handled upstream: `duplicate.py`'s existing
`detect_duplicates()` compares every incoming row against the book by bank id first, then by
amount/date/description, independently of what pairing does. A row whose counterpart leg was
written by an earlier run is itself unchanged by this feature — it still matches an existing
split and is classified `DUPLICATE` (or `POSSIBLE_DUPLICATE`) before pairing ever sees it. Only
the rows that survive as `NEW` are candidates for pairing, so FR-005 needs no new "does this
already exist" check.

**Alternatives considered**: Have `transfer.py` independently scan `ExistingSplit` records for
a matching counterpart. Rejected: it would duplicate `duplicate.py`'s matching rules and risk
disagreeing with them about what counts as "the same transaction" (`specs/TECHNICAL.md`
§Duplicate Detection already owns this rule).

## D-002: `transfer.py` is a new, pure, book-free module

**Decision**: `find_transfer_pairs(rows: Sequence[ImportedTransaction]) -> TransferPairingResult`
takes only the `NEW` rows for the current run and returns which rows paired, which were left
ambiguous, and (implicitly, as whatever remains) which were unpaired. It takes no `Path`, no
`BookAccounts`, no `ExistingTransaction`.

**Rationale**: Matches the module boundary `specs/TECHNICAL.md` already draws for
`duplicate.py` and `reconcile.py` — one concern per module, testable without a book
(`AGENTS.md` §Project Structure, `architecture.md` §Module layout). Pairing is pure matching
over records already in memory: two different mapped accounts, opposite amounts, no tolerance,
dates within 3 days (FR-001).

**Alternatives considered**: Fold pairing into `duplicate.py` as another classification tier
(like `AMOUNT_MISMATCH` was for spec 003). Rejected: pairing matches two *incoming* rows against
each other, not an incoming row against the book, so it is a different axis of comparison, not
another duplicate-classification branch; keeping it separate avoids overloading
`DuplicateClassification`.

## D-003: Rules load and validate in two steps, mirroring `parsers/formats.py`

**Decision**: `rules.py`'s `RulesFile.load(path)` parses the TOML file and performs structural
validation only (unknown keys, missing `pattern`/`account`, duplicate... none of that requires
the book) — exactly as `_FormatsFile` does for the formats file. A second step,
`validate_rules(raw_rules, accounts: BookAccounts) -> tuple[CategoryRule, ...]`, resolves each
rule's account name via `BookAccounts.by_full_name()` and rejects (as a new `RulesFileError`,
a `DataError` subclass) any rule naming a missing or placeholder account — run once, before any
row is categorised (FR-009), never lazily per match.

**Rationale**: Keeps the same two-phase shape the codebase already uses for formats + account
mapping (parse the file without a book, then cross-reference the book), and gives FR-009's "data
error, nothing written" requirement one single place to fail fast.

**Alternatives considered**: Resolve each rule's account the first time it matches a row.
Rejected: a rule that never matches anything in a given run would then never be validated,
directly contradicting FR-009 ("every rule's target account" is validated, not just the ones
used).

## D-004: Rule matching is case-insensitive substring, first match in file order wins

**Decision**: `RuleSet.match(narrative) -> CategoryRule | None` iterates rules in the order
they appear in the TOML file and returns the first whose `pattern.casefold()` is a substring of
`narrative.casefold()`.

**Rationale**: Confirmed directly by the spec's Clarifications session; no regex engine, no
extra normalisation (punctuation, whitespace) beyond case-folding, keeping the matcher a single
pass with no new dependency.

**Alternatives considered**: Regex patterns, exact match, most-specific-match-wins — all
rejected in the clarification session as adding complexity (regex) or brittleness (exact match)
without a concrete requirement driving them.

## D-005: `import_write.py`'s transaction builder is generalised, not duplicated

**Decision**: `_transaction_xml(row, imbalance_guid, currency)` becomes
`_transaction_xml(row, counter_guid, currency)` — the second split's target account guid is a
parameter, not hard-coded to Imbalance. The existing call site (no rule, no pair) passes the
Imbalance guid exactly as before; a rule-routed row passes the rule's resolved account guid
instead. A new sibling, `_transfer_transaction_xml(row_a, row_b, currency)`, builds one
transaction with two *real*-account splits (no Imbalance leg at all) for a `TransferPair`; each
split still carries its own row's `online_id` slot when that row has a `bank_id`, unchanged from
today.

**Rationale**: A rule-routed row is structurally identical to today's Imbalance-routed row
(one real account, one balancing split) — only the balancing split's target account changes, so
widening one parameter is simpler and lower-risk than a parallel function. A transfer pair is
structurally different (two real-account splits, no Imbalance split at all), so it gets its own
builder rather than being shoehorned into the same one.

**Alternatives considered**: Always write an Imbalance split and let a human move it later via
GnuCash itself. Rejected: that is exactly the manual cleanup both GitHub issues ask to remove.

## D-006: New model fields, following the `corrections` precedent

**Decision**: `models.py` gains:

- `CategoryRule(pattern: str, target_account: BookAccount)`
- `CategorisationOutcome(row: ImportedTransaction, matched_rule: CategoryRule | None, target_account_guid: str)`
- `TransferPair(row_a: ImportedTransaction, row_b: ImportedTransaction)`
- `TransferPairingResult(pairs: tuple[TransferPair, ...], ambiguous: tuple[ImportedTransaction, ...])`

`ImportBatch` gains `transfer_pairs: tuple[TransferPair, ...] = ()` and
`categorisations: tuple[CategorisationOutcome, ...] = ()`.

**Rationale**: `specs/003-imbalance-adjustment` already set the precedent of adding a traceable
field to `ImportBatch` (`corrections`) rather than inferring after the fact what was written and
why; the same approach lets the dry-run preview (FR-006, FR-013) and the import summary
(FR-014) read directly off these fields instead of re-deriving them.

**Alternatives considered**: Compute categorisation/pairing facts only at print time, without
a persisted result object. Rejected: `cli.py` needs the same facts both for the dry-run preview
and, on `--apply`, for what actually got written — a single computed result, threaded through
both, avoids recomputing (and risking disagreement) twice.

## D-007: `reconcile.py` and `duplicate.py`'s own matching logic are unchanged

**Decision**: No change to either module.

**Rationale**: Both already operate purely on `online_id`/amount/date/description; neither
cares which other account a split's counterpart split lives in. A transfer-paired transaction's
splits are reconciled exactly like any other split once written — `reconcile_account()`'s
per-account balance math only sums the splits actually posted to that account, which is
identical whether the counterpart split sits in Imbalance, a rule's account, or the other side
of a transfer.

**Alternatives considered**: Teach `reconcile.py` to recognise a paired transaction specially.
Rejected: nothing in its contract (`tool_imported_matches`, `reconciled_balance`) depends on
transaction topology, only on individual splits' `online_id` and reconciled state.

## D-008: `--rules FILE` is a new, `import`-only, optional flag

**Decision**: `import` gains `--rules FILE`, following `--formats`'s own precedent: absent
means "no rules configured" (FR-016, never an error); present and unparsable is a `DataError`
(exit 3, nothing written); present and valid is loaded, validated against the book (FR-009),
and applied to every row `transfer.py` left unpaired. `reconcile` gains no new flag.

**Rationale**: `reconcile` never writes a new transaction, so it never decides where a new
split's balancing leg goes; it only needs a split's `online_id`, already available regardless
of this feature (D-007).

**Alternatives considered**: Add `--rules` to `reconcile` too, for symmetry with `--formats`.
Rejected: it would be accepted but have no effect, which is worse for CLI consistency
(Principle III) than not offering it at all.

## D-009: Transfer pairing has no opt-out flag

**Decision**: Pairing always runs on every `import`; there is no `--no-pair-transfers` or
similar.

**Rationale**: An ambiguous or non-matching outcome falls through to exactly today's behaviour
(FR-003, FR-007), so enabling pairing by default carries no behavioural risk to gate behind a
flag — unlike `--allow-imbalance-adjustment` (spec 003), which *does* change what an existing
split's amount becomes and so must be opt-in.

**Alternatives considered**: An opt-out flag for users who want every leg of a transfer
recorded as two separate transactions. Deferred, not rejected outright: no evidence of demand in
either GitHub issue; can be added later without breaking existing behaviour if asked for.
