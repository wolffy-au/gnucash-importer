# Research: MVP Import and Reconcile

## Decision: fork or patch gnewcash

**Decision**: Use a fork or pinned patch of gnewcash 1.4.0 for the prototype and final writer,
unless prototype round trips prove the fork is unsafe.

**Rationale**: The dependency's lot-id bug prevents loading some real books, but patching its
reader and writer can preserve GnuCash semantics without maintaining a separate XML writer.
The prototype must cover plain/gzip round trips and lots, prices and scheduled transactions.

**Alternatives considered**:
- Upstream fix: rejected for MVP because release timing is outside the project.
- Minimal custom XML writer: retained only as a fallback if patched gnewcash changes unrelated
  book data or cannot preserve round trips.
- Keeping gnewcash unchanged: rejected because issue 11 identifies a confirmed blocker.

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

## Decision: reconciled state scope

**Decision**: Option B. Mark only splits written by this tool. Do not amend the constitution.

**Rationale**: It avoids changing existing hand-entered transactions and is consistent with the
current non-destructive rule.

**Alternatives considered**:
- Option A: amend the constitution to allow reconciled state/date updates on matched existing
  splits. Rejected for MVP to avoid broadening the write exception.
