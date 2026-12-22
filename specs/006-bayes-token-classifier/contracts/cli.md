# CLI Contract: Combined-Evidence Bayesian Categorisation

Extends `specs/004-transfers-and-rules/contracts/cli.md`'s `import` command and adds one new
subcommand, `bayes-accuracy`, following `suggest-rules`'s own precedent. The `read` and
`reconcile` commands are unchanged (research.md D-010).

## `import` command (extended)

```text
gnucash-importer import EXPORT [EXPORT ...]
  --book BOOK
  [--formats FILE]
  [--format NAME]
  [--account FULL:ACCOUNT:NAME]
  [--apply]
  [--accept-possible-duplicate SOURCE_FILE:LINE [--accept-possible-duplicate SOURCE_FILE:LINE ...]]
  [--allow-imbalance-adjustment]
  [--rules FILE]
  [--no-bayes-categorisation]
```

### New flag: `--no-bayes-categorisation`

- **Absent** (default — Clarifications Q1): for every row no `--rules` entry matched, `import`
  cleans the book's own Bayesian history in-memory (FR-003) and attempts to categorise the row
  from it (FR-002, FR-004). A row where no candidate account meets the margin is posted to
  `Imbalance`, exactly as it is today (FR-005).
- **Present**: this method never runs. Every row behaves exactly as it did before this
  feature existed — a row with no matching rule posts straight to `Imbalance`.
- Has no effect on `--rules`, `--accept-possible-duplicate` or `--allow-imbalance-adjustment`'s
  own behaviour; every flag combines freely. This method is never consulted for a row an
  explicit rule already matched (FR-006), with or without this flag.

### Output (extended)

- The dry-run preview's existing "Rule matches:" section is unchanged. A new "Bayes matches
  (book's own learned history):" section lists every row this method categorised, the chosen
  account, and the margin (e.g. `leads 42 to 3`) — visibly separate from rule matches and from
  the uncategorised/Imbalance count (FR-007, SC-003).
- The existing "Uncategorised (no rule, no transfer pair)" line's count only reflects rows
  with neither a rule match nor a bayes match, same meaning as today extended to the new
  source.
- Output privacy is unchanged: this method only ever shows the user's own account names and
  historical tokens, already text they themselves categorised in GnuCash — never new content
  from the current export.

### Exit codes (unchanged)

- `0`: preview succeeded, or apply completed with reconciliation agreement.
- `2`: usage error or lock error.
- `3`: invalid export, format, rules or book content.
- `4`: reconciliation mismatch, pre-write or post-write.

A row this method categorises is written exactly like a rule-routed row: one real account,
one balancing split, same backup-before-`--apply` and dry-run-by-default guarantees (FR-012).

## `bayes-accuracy` command (new)

```text
gnucash-importer bayes-accuracy
  --book BOOK
```

Reads the book's existing transactions and its own cleaned Bayesian history (read-only; never
writes anything, never takes `--apply`). For every historical transaction already posted to a
real account or to `Imbalance`, re-derives what this method would have proposed using
leave-one-out history (research.md D-008), then reports:

```text
Evaluated:    <evaluated_count> transaction(s)
Attempted:    <attempted_count> (<attempted_count>/<evaluated_count>) — this method would have proposed something
  Correct:    <correct_count> (<correct_count>/<attempted_count> of attempted)
  Wrong:      <wrong_count> (<wrong_count>/<attempted_count> of attempted)
<if wrong_count &gt; 0>
  Wrong by account (most often wrong first):
    <account full_name>: <count>
    ...
Declined:     <declined_count>  (a real account existed; this method stayed silent — safe, not wrong)
Not comparable: <not_comparable_count>  (originally posted to Imbalance, nothing proposed)

<if too_little_history>
Too few already-categorised transactions to produce a meaningful rate (fewer than 100).
```

"Attempted" and "Correct"/"Wrong" together answer FR-009's two fractions: how often this
method would have categorised something at all, and, of those, how often it would have been
right. "Declined" is reported separately from "Wrong" — the two are not the same outcome:
declining is the safe behaviour FR-005 exists to encourage, never collapsed into the same
count as a confidently wrong guess (`/speckit-analyze` finding F2).

"Wrong by account" breaks the `Wrong` count down by the account the user actually chose
(never by account number — FR-017 masking still applies), highest count first, so a user can
tell which accounts or description patterns this method is least trustworthy for (US3/AC2,
data-model.md's "Retrospective accuracy report... breakdown of where it disagreed"). A wrong
outcome whose real account could not be identified (no non-BANK/CREDIT counter split) is
grouped under `(no identifiable account)` rather than dropped. Omitted entirely when
`wrong_count` is `0`.

### Exit codes

- `0`: report produced, regardless of the correct/incorrect rate itself — a low rate is
  information for the user, not a failure.
- `2`: usage error (missing/unopenable `--book`).
- `3`: invalid book content.

### Output

- Never writes to the book. Never requires `--apply` (there is nothing to apply).
- Account numbers and any masked identifiers follow the same masking rules
  (`contracts/cli.md`, FR-017 in `specs/004-transfers-and-rules`) as every other command's
  output.
