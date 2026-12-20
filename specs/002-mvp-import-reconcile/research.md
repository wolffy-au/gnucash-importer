# Research: MVP Import and Reconcile

## Decision: minimal writer, not gnewcash

**Decision** (superseded 2026-12-19, prototype evidence): drop gnewcash entirely — it is
removed from `pyproject.toml` — and keep the minimal writer prototyped for issue #11:
`import_write.apply_import` inserts one `<gnc:transaction>` block as text, ahead of
`<gnc:template-transactions>` (or `</gnc:book>` if there is none), and
`mark_imported_reconciled` updates a matched split's `<split:reconciled-state>` and
`<split:reconcile-date>` the same way. `book.py` already read the book this way (plain
`defusedxml`, no gnewcash) before this feature; writing now matches that.

**Evidence**: `tests/test_import_write.py` proves, on synthetic plain and gzip books
containing a lot, a pricedb price and a scheduled transaction with its template, that
`apply_import` writes one correctly balanced transaction, carries the bank id through as
`online_id`, and leaves every other byte of the file identical — checked by stripping the
inserted transaction and the transaction-count bump back out and diffing against the
original, not just spot-checking a few fragments. (2026-12-19, SC-009 closed) This devcontainer
does carry a real `gnucash`/`python3-gnucash`; opening both the fixture and the
`apply_import`/`mark_imported_reconciled` output through that engine (not just the GUI's
Check & Repair, which is not scriptable from the Python bindings, but the same `libgnucash`
loader and `Transaction.GetImbalanceValue()`) found and fixed two real tag-name bugs this
research previously documented as correct: the writer and the existing-split reader both
used `<split:reconcile-state>`, which is not a tag GnuCash's own XML backend recognises —
real GnuCash splits carry `<split:reconciled-state>` (note "reconciled"). Both books now load
with zero backend warnings/errors and every transaction's imbalance is zero, including after
`apply_import` and `mark_imported_reconciled` on both plain and gzip books; a literal GUI
Check & Repair / Reconcile-window pass is still unverified since neither is reachable from the
Python bindings.

**Rationale**: The original plan (a fork or pinned patch of gnewcash 1.4.0) assumed gnewcash
had to be fixed to be usable at all. The actual blocker (pbromwelljr/gnewcash#49, lots) only
affects gnewcash's *reader*, which this project never uses — `book.py` already reads with
`defusedxml` directly (see `specs/001-bank-csv-parser/research.md`, R1). The writer side needs
far less than a whole GnuCash object model: one balanced transaction, inserted at a known
point, or one split's reconciled-state/date fields updated in place. A working, round-trip-
proven minimal writer that drops a dependency outright is simpler than maintaining a fork of
a library whose only other capability (full book read/write) this project does not need.

**Alternatives considered**:
- Fork or pinned patch of gnewcash: rejected after the prototype — it would add and maintain a
  forked dependency to solve a reader-side bug this project's reader never hits, for writer
  capability this project does not use beyond inserting transactions and flipping two fields.
- Upstream fix: rejected for MVP because release timing is outside the project; moot now that
  gnewcash is not a dependency at all.
- Keeping gnewcash unchanged and unused: rejected — no reason to keep a dependency neither the
  reader nor the writer touches.

**Follow-up risk, closed in T043**: the inserted transaction used to hardcode `CURRENCY:AUD`
rather than reading the book's actual default commodity. `import_write._book_currency` now
reuses the first `<trn:currency>` found in the book instead; a book with no transaction yet
to read from still falls back to `CURRENCY:AUD`, which remains a real (documented, much
narrower) risk for a brand-new, genuinely multi-currency book, not closed further here.

## Decision: duplicate matching

**Decision**: Match account splits first. Prefer both-side `online_id`, otherwise match amount,
date and normalised description. Use a count-aware three-calendar-day window only to report
possible duplicates.

**Rationale**: It recognises transfers and repeated purchases without conflating legitimate
identical transactions. A description mismatch in the small date window remains visible rather
than being auto-added or auto-dropped.

**Alternatives considered**:
- Whole-transaction matching: rejected because transfers already entered from the other account
  would not be recognised at the bank split level.
- Longer or fixed 30-day windows: rejected as more likely to produce false positives.

## Decision: reconciliation mismatch

**Decision**: Report preexisting mismatch separately. Apply may proceed only when the import does
not introduce an additional mismatch; otherwise block apply.

**Rationale**: This preserves prior user state while preventing the tool from worsening the
bank/book difference.

**Alternatives considered**:
- Block every preexisting mismatch: safer, but can make a historically valid book unusable.
- Hide preexisting mismatch: rejected because it violates actionable reconciliation reporting.

## Decision: post-write mismatch handling

**Decision**: If reconciliation checked again after a write finds a mismatch, leave the written
transactions in place and report the run as failed, rather than restoring the original book.

**Rationale**: The pre-write check already blocked every mismatch the import could foresee, so a
post-write mismatch means the book changed through another path during the run (lock race,
concurrent edit). Rolling back would discard an otherwise-valid write and hide that signal;
reporting failure in place keeps the backup available for manual recovery and makes the race
visible.

**Alternatives considered**:
- Automatic rollback to the pre-write backup: rejected because it would silently discard a
  write that may still be correct and masks the underlying race.

## Decision: account-level `online_id` as a mapping source (issue #7)

**Decision**: Read `BookAccount.online_id` (the account's own `online_id` slot — same key as the
split-level slot, `book.py::_ONLINE_ID_KEY`) for read-only visibility, but do not add it to
`mapping.resolve_account` as a third way to match an export row's account value, and do not use
it for the cross-account mis-mapping check below either — that check compares `row.bank_id`
against `ExistingSplit.online_id` (the pre-existing split-level field), never the account-level
one. A bank_id that matches a split's `online_id` in an account other than the one the row was
mapped to is reported (`DuplicateClassification.NEW` with `duplicate.CROSS_ACCOUNT_BANK_ID_REASON`),
not auto-corrected: the import still runs, the mapping decision stays with the user.

**Rationale**: GnuCash's own importers build an account's `online_id` differently per import
method, confirmed from the GnuCash OFX/AqBanking source and mailing-list threads (2026-12-20):
the OFX importer uses libofx's `ACCTID` (+ `ACCTKEY` when libofx supplies one, with a documented
trailing-space quirk when it does not), while AqBanking builds roughly `bankcode + accountnumber`.
Neither resembles what a bank CSV export's account column holds in this project's own formats
(`Serial`-style ids are per-transaction bank ids, not account numbers formatted either of those
ways). Treating account `online_id` as a mapping source would either never fire (dead weight) or,
worse, fire on a coincidental digit overlap with the wrong account — unacceptable for a tool that
writes into a real household's book. The existing CSV-account-map and account-code sources
remain the only ways `resolve_account` matches an export row to an account.

**Open question answers (from the issue)**:
- *Do GnuCash's OFX and CSV importers write different `online_id` formats for the same bank?*
  Yes for OFX vs. AqBanking (the two importer paths GnuCash itself ships with online-banking
  support; a bank CSV export is read by neither — this project's own parser handles CSV).
  Switching import method for the same account produces a different `online_id` and breaks
  prior matching (gnucash-devel, 2015-11, "semantics of importer account_id"). This project's own
  equality check (split-level `bank_id` == `online_id`) is unaffected: it compares the export's
  per-transaction bank id against a split's `online_id`, which keeps whatever format the id had
  when a prior tool run or GnuCash import wrote it; it is only the *account-level* id whose format
  varies by import path, which is exactly why it is not used for mapping (above).
- *Should a bank id matching in a different account be reported as a probable mis-mapping?*
  Yes — implemented as described above, surfaced in `import`'s preview under "Probable account
  mis-mappings".

**Alternatives considered**:
- Match CSV export account values against `BookAccount.online_id` directly: rejected per the
  format-mismatch rationale above.
- Silently leave a cross-account bank-id match as plain `NEW`: rejected — it would hide a likely
  account-mapping mistake (e.g. the wrong `--account`, or a CSV account-map entry pointing at the
  wrong account) that duplicate detection is well placed to notice, since it already has both
  the incoming bank id and every account's splits in hand.
- Block the import on a cross-account match: rejected as too strong — the id format is
  heuristic (a short bank "Serial" value could coincidentally recur), so this stays a warning the
  user can act on, not a hard failure.

## Decision: reconciled state scope

**Decision**: Option B. Mark only splits written by this tool. Do not amend the constitution.

**Rationale**: It avoids changing existing hand-entered transactions and is consistent with the
current non-destructive rule.

**Alternatives considered**:
- Option A: amend the constitution to allow reconciled state/date updates on matched existing
  splits. Rejected for MVP to avoid broadening the write exception.
