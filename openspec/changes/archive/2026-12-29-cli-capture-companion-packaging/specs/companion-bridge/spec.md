## ADDED Requirements

### Requirement: Companion CLI SHALL recover from corrupt state files and TUI subtitle SHALL reflect unpair
`diting companion pair` and `diting companion unpair` SHALL catch malformed or unreadable `diting-companion.json` state files, log a warning to stderr, and proceed to overwrite or remove the corrupt file instead of crashing. `subtitle_chip(sink)` SHALL check `_sink_unpaired(sink)` first and return `t("companion: unpaired")` after a remote or external unpair.

#### Scenario: Corrupt companion state does not block pair or unpair
- **WHEN** `diting-companion.json` contains invalid JSON or a non-object payload
- **THEN** `diting companion unpair` removes it cleanly and `diting companion pair` overwrites it cleanly after warning on stderr

#### Scenario: Unpaired sink updates TUI subtitle chip
- **WHEN** a companion sink has been unpaired remotely or on disk
- **THEN** `subtitle_chip(sink)` returns `t("companion: unpaired")` instead of `t("companion: on")`
