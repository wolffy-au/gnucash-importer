# Data Model: MVP Import and Reconcile

## Design-level class diagram

![Design-level class diagram of the data model](diagrams/class-data-model.svg)

*Class: exact field names and types for every entity below, including the `DuplicateClassification`
and `ReconciliationStatus` enums. The conceptual version in `spec.md` covers the same entities at
business level; this one is the implementation contract. Source:
[`diagrams/class-data-model.puml`](diagrams/class-data-model.puml).*

## ExistingSplit

- `guid`: stable split identifier
- `account_guid`: owning GnuCash account
- `amount`: exact Decimal amount
- `reconciled_state`: GnuCash state
- `reconciled_date`: optional date
- `online_id`: optional bank transaction id

## ExistingTransaction

- `guid`: stable transaction identifier
- `date`: transaction date
- `description`: normalised display text
- `splits`: split collection

## IncomingRow

- `account`: mapped GnuCash account
- `date`: row date
- `amount`: exact Decimal
- `description`: normalised narrative
- `bank_id`: optional transaction id
- `source_file` and `source_line`

## DuplicateResult

- `classification`: `NEW`, `DUPLICATE`, or `POSSIBLE_DUPLICATE`
- `incoming`: matched incoming row
- `matched_splits`: count-aware existing split matches; also set, with `classification` still
  `NEW`, when `incoming.bank_id` matches an `online_id` in a *different* account than
  `incoming.account` — a probable account mis-mapping (issue #7), never auto-corrected
- `reason`: stable human-readable reason

## ReconciliationResult

- `account`: mapped GnuCash account
- `opening_book`: opening book balance
- `opening_bank`: opening bank balance, or none when the export's format carries no balance
  column (`status` is then `UNAVAILABLE`)
- `closing_book`: closing book balance
- `closing_bank`: closing bank balance, or none under the same `UNAVAILABLE` condition
- `difference`: exact Decimal difference, or none when `status` is `UNAVAILABLE`
- `preexisting_difference`: prior mismatch, if any
- `introduced_difference`: mismatch introduced by proposed new rows
- `status`: `AGREE`, `MISMATCH`, or `UNAVAILABLE`

## ImportBatch

- `exports`: source export paths
- `new_rows`: rows that will be written
- `accepted_possible_duplicates`: possible duplicates explicitly accepted
- `transactions`: the rows actually written (`IncomingRow`s), in write order; empty when
  there was nothing to write
- `backup_path`: original-book backup

## WriteDecision

- `implementation`: forked gnewcash, patched gnewcash or minimal writer
- `plain_round_trip`: pass/fail evidence
- `gzip_round_trip`: pass/fail evidence
- `unrelated_data_changed`: pass/fail evidence
- `gnucash_check_repair`: pass/fail evidence
- `dependency_state`: gnewcash retained, pinned or replaced
