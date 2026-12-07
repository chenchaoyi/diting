## ADDED Requirements

### Requirement: Consistent global flag forwarding to stream and capture
`diting --ble-presence-gate <dur> --notify stream` SHALL forward both flags to `CaptureEngine`, and `diting --scene <name> capture start` SHALL persist `--scene <name>` into the detached `stream` argv.

#### Scenario: Detached capture inherits scene flag
- **WHEN** a user invokes `diting --scene office capture start --name work`
- **THEN** `SessionStore.build_argv()` includes `--scene office` before `stream`
