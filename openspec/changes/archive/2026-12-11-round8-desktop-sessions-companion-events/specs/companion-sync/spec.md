## ADDED Requirements

### Requirement: Companion Modal Pre-Save Relay Validation and Camera CLI JSON Mode
`CompanionScreen` SHALL validate `qr_uri()` before persisting a newly generated pairing state or reloading the app sink, and `diting companion camera` SHALL support `--json` for `status`, `on`, `off`, and error responses.

#### Scenario: Malformed DITING_COMPANION_RELAY when opening Companion modal
- **WHEN** `DITING_COMPANION_RELAY` is set to a non-HTTP(S) URL and the Companion modal composes while unpaired
- **THEN** no pairing file is written to disk and the modal renders an inline error without crashing
