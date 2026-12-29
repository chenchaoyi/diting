## ADDED Requirements

### Requirement: Duplicate TCC-redacted Wi-Fi scan rows SHALL receive unique selection keys
When multiple `ScanResult` rows share the same base `_scan_row_key()` (for example, multiple redacted BSSIDs on the same channel), the Wi-Fi scan panel and keyboard cursor SHALL assign unique sequential suffixes (`#2`, `#3`, ...) so `↑`/`↓` traverses every row and highlights only the active row.

#### Scenario: Redacted rows on the same channel step without trapping the cursor
- **WHEN** three redacted `ScanResult` entries share channel 36 and the user presses `↓` twice
- **THEN** selection advances cleanly through all three distinct row keys
