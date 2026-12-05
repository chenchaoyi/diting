## ADDED Requirements

### Requirement: Managed session directories and records SHALL enforce `0700`/`0600` permissions
`SessionStore` SHALL create its state directories (`_root`, `sessions`, `captures`) with mode `0700` and atomically write session JSON records with mode `0600`.

#### Scenario: Session store creates private directories and records
- **WHEN** `SessionStore.write_record()` persists a new capture session
- **THEN** `sessions/` and `captures/` have mode `0700` and the session record JSON has mode `0600`
