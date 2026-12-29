## ADDED Requirements

### Requirement: Analyzer SHALL rank yaml/auto scene sources above default and keep BLE glossary accurate
`analyze()` SHALL rank `session_meta` scene sources `cli > env > yaml > auto > default` and `render_markdown()` SHALL describe scene-based BLE presence gating and cluster merging in its EN and ZH glossaries.

#### Scenario: Auto-detected scene beats default across merged logs
- **WHEN** `analyze()` merges a `default` `home` `session_meta` with an `auto` `office` `session_meta`
- **THEN** the `auto` source outranks `default`
