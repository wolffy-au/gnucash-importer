# Implementation Plan: Per-Account Skip on Apply for Unresolved Reconciliation Mismatches

**Spec**: [spec.md](spec.md) | **Contract**: [contracts/cli.md](contracts/cli.md)

## Status: documentation catch-up, not a new implementation

Unlike `specs/001`-`004`, this feature's implementation, tests and `--help` text were already
written and merged to `main` before this spec existed (commits `fe5e92a`, `40fcf6b`,
`ac6dd20`): a `spec-alignment` review ahead of the v0.5.0 release found the shipped
`--skip-unreconciled-accounts` flag had no FR or contract behind it, and the user chose to
write this addendum spec before the release rather than after.

Because there is no new code to design or implement, this directory omits `data-model.md`
(no new domain entity — see spec.md's Key Entities), `research.md` (no open technical
questions; the design is already shipped and tested), `quickstart.md` (redundant with
README.md's existing `--skip-unreconciled-accounts` bullet) and `tasks.md` (no tasks: nothing
to run through `speckit-tasks`/`speckit-implement`).

## What this spec's own work consisted of

1. `spec.md` and `contracts/cli.md` in this directory, describing the already-shipped
   behaviour to the same standard as `specs/002` and `specs/003`.
2. Edits to `specs/002-mvp-import-reconcile/spec.md` FR-011 (carve-out already landed via a
   separate `docs-uplift` pass, commit `881518f`, folded into `main` ahead of this spec).
3. Edits to `specs/003-imbalance-adjustment/spec.md` (FR-002, FR-011 carve-outs; FR-009's
   preview-detail text corrected to match the richer output `fe5e92a` shipped) and its
   `contracts/cli.md` Output section.
4. An amendment to `.specify/memory/constitution.md` Principle VII (v1.2.0 → v1.3.0),
   following the same versioning convention `specs/002` and `specs/003` used for their own
   principle amendments.
5. Three new UML diagrams (`diagrams/use-cases.puml`, `activity-skip-apply.puml`,
   `state-account-outcome.puml`), validated and rendered with the local `plantuml` binary;
   four more diagram types are reused unchanged from `specs/002-mvp-import-reconcile` per the
   UML Diagram Coverage table in `spec.md`.

## Verification

The existing implementation's test suite (`tests/test_cli.py`, the
`--skip-unreconciled-accounts` tests added alongside commit `40fcf6b`) already covers every
acceptance scenario in `spec.md`; no new tests were written for this spec, since it documents
behaviour the tests already verify. `bash scripts/pre_commit_checks.sh` was re-run after these
documentation edits to confirm nothing else broke.
