## v0.5.0 (2026-12-21)

### Feat

- **cli**: add --skip-unreconciled-accounts to import per account
- **cli**: show source location and narrative in amount-mismatch preview

### Fix

- merge quality-uplift's duplicate-literal fix for v0.5.0
- **cli**: extract duplicated argparse help strings to constants
- **cli**: document every import/reconcile option in --help

## v0.4.0 (2026-12-20)

### Feat

- **cli**: add transfer pairing and categorisation rules
- **dedupe**: warn when a bank id matches a split in another account

### Fix

- **dedupe**: reuse the online_id slot-key constant in the split reader

### Refactor

- extract helpers to reduce cognitive complexity
- **cli**: reuse import_write's Imbalance lookup in categorisation

## v0.3.0 (2026-12-20)

### Feat

- **cli**: add --allow-imbalance-adjustment opt-in split correction
- **dedupe**: add AMOUNT_MISMATCH classification tier

### Fix

- **cli**: harden amount-mismatch correction against bad matches

## v0.2.1 (2026-12-19)

### Fix

- **tests**: make the synthetic fixture book load in real GnuCash
- **book**: correct split reconciled-state tag name

## v0.2.0 (2026-12-19)

### Feat

- **book**: mark only tool-imported matched splits reconciled (#15)
- **book**: wire guarded import apply and reconciliation gate (#14)
- **reconcile**: report per-account balance reconciliation (issue #13)
- **dedupe**: report duplicate and possible-duplicate rows (issue #12)
- **book**: prove the GnuCash write path for US1 (issue #11)
- **ci**: run the SonarQube scan in CI
- **ci**: track SonarCloud config and wire coverage into it

### Fix

- **tests**: remove fixture CLI path input
- **ci**: correct Sonar suppression comments
- resolve new SonarCloud issues
- **cli**: report book read errors in import commands
- **book**: preserve exact Decimal amounts
- **ci**: exclude scripts/ from SonarQube's coverage metric
- **ci**: suppress the two accepted S8541 findings in ci.yml
- **parsers**: split a composite assertion in the UTF-8 problem test
- **parsers**: simplify the amount regex below the complexity gate
- **ci**: exclude tests/ from SonarQube's main-source scan
- **ci**: skip the SonarQube scan on fork pull requests
- **ci**: install dependencies wheel-only and hash-verified
- **scripts**: match _check_one's scopes type to area_scopes' return type
- **scripts**: guard git log against revision argument injection
- **cli**: fill the empty path-check block
- **parsers**: tighten the number regex and resolve input paths
- **book**: extract duplicated slot:key/slot:value XML tags

## v0.1.0 (2026-12-18)

### Feat

- **parsers**: choose formats and validate the formats file
- **cli**: read single-account exports alone or several at once
- **cli**: report export and mapping defects with their location
- **cli**: read an all-accounts export into checked records
- **book**: read book accounts, errors and export formats

### Fix

- **parsers**: reject negative debits, empty accounts and bad CSV
- **deps**: require pytest 9.0.3+ to clear PYSEC-2026-1845
