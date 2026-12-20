# CLI Contract: Transfer Pairing and Categorisation Rules

Extends `specs/002-mvp-import-reconcile/contracts/cli.md`'s `import` command (as already
extended once by `specs/003-imbalance-adjustment/contracts/cli.md`). The `read` and `reconcile`
commands are unchanged by this feature (research.md D-008).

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
```

### New flag: `--rules FILE`

- **Absent** (FR-016): behaviour is exactly as it is today — every row not paired as a
  transfer posts to `Imbalance`. Never an error.
- **Present, but the path does not exist or cannot be opened**: a usage error (exit `2`), the
  same way a missing or unopenable `--formats` file is today (`_check_paths`). Never a
  `RulesFileError`.
- **Present, path opens, but the content fails to parse** (FR-015): a `RulesFileError` (data
  error, exit `3`), the same way malformed `--formats` content is today. Nothing is written.
- **Present and parses, but names an account absent from the book, or a placeholder account**
  (FR-009): a `RulesFileError` naming the offending rule and account, exit `3`. Nothing is
  written, even for rows that would have matched a *different*, valid rule.
- **Present and every rule's target account validates**: applied to every row transfer pairing
  (below) left unpaired. The first rule (in file order) whose pattern is a case-insensitive
  substring of the row's description wins (FR-010, FR-011); a row matching no rule posts to
  `Imbalance` exactly as without the flag (FR-012).
- Has no effect on `--accept-possible-duplicate` or `--allow-imbalance-adjustment`'s own
  behaviour; all three flags combine freely.

### Transfer pairing (always on, no flag)

- Runs on every `import`, before categorisation rules are applied, on the rows duplicate
  detection already classified `NEW` for this run (research.md D-001).
- An unambiguous pair (FR-001, FR-002) is written as one transaction with a split in each real
  account, never through `Imbalance`.
- An ambiguous candidate (FR-003) or a row with no candidate (FR-007) is imported individually,
  exactly as it would be without this feature — via `--rules`, if given and matching, else
  `Imbalance`.

### Output (extended)

- The dry-run preview gains a "Transfer pairs" section naming each pair's two accounts, dates
  and amount, and an "Ambiguous transfer candidates" section naming every row left unresolved
  (FR-006).
- For every row a rule matched, the preview names the rule and the chosen account (FR-013).
- The import summary gains a line reporting how many rows matched no rule and no transfer pair
  (FR-014), alongside the existing per-account figures.
- A successful apply's final line is unchanged in format; transfer-paired transactions and
  rule-routed rows are counted in the existing "Wrote N transaction(s)" total.
- Output privacy is unchanged: account numbers and `online_id` values are shown only masked to
  their last 4 characters (FR-017); rule patterns and target account names are shown in full,
  since they are the user's own configuration, not bank data.

### Exit codes (unchanged)

- `0`: preview succeeded, or apply completed with reconciliation agreement.
- `2`: usage error or lock error.
- `3`: invalid export, format, rules file or book content (including an invalid `--rules` file
  or a rule naming a missing/placeholder account).
- `4`: reconciliation mismatch, pre-write or post-write.
