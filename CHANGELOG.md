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
