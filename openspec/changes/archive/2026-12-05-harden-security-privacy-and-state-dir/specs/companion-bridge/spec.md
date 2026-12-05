## ADDED Requirements

### Requirement: Companion state SHALL default to `~/.config/diting/` with CWD fallback, `0600` atomic writes, and a split sequence cursor
When `DITING_COMPANION_STATE` is unset, `default_state_path()` SHALL resolve to `~/.config/diting/diting-companion.json` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./diting-companion.json` in the current working directory only if the config-dir file does not exist yet. Saving `PairingState` SHALL create the parent directory with mode `0700` and atomically write the JSON file with mode `0600`.

The monotonic event sequence (`last_seq`) SHALL persist to a dedicated channel-scoped sibling cursor file (`<state>.seq`, mode `0600`, lock-serialized) rather than rewriting `diting-companion.json` on `next_seq()`, so concurrent processes (e.g. a running monitor calling `next_seq()` while `diting companion camera on` writes `camera_enabled: true`) SHALL NOT overwrite each other's config changes. `load_state()` SHALL read the effective `last_seq` as the maximum of the JSON value and matching-channel `.seq` cursor, and `clear_state()` SHALL remove both the state file and cursor file.

#### Scenario: Fresh pairing writes to `~/.config/diting/` without polluting CWD
- **WHEN** `DITING_COMPANION_STATE` is unset and neither `~/.config/diting/diting-companion.json` nor `./diting-companion.json` exists
- **THEN** `default_state_path()` resolves to `~/.config/diting/diting-companion.json` and `save()` writes it atomically with `0600` permissions inside a `0700` directory

#### Scenario: Existing CWD pairing state continues working via fallback
- **WHEN** `DITING_COMPANION_STATE` is unset, `~/.config/diting/diting-companion.json` does not exist, and `./diting-companion.json` exists
- **THEN** `default_state_path()` resolves to `./diting-companion.json`

#### Scenario: `next_seq()` does not clobber concurrent `camera_enabled` edits
- **WHEN** process A holds a loaded `PairingState(camera_enabled=False)`, process B sets `camera_enabled=True` and saves `diting-companion.json`, and process A subsequently calls `next_seq()`
- **THEN** reloading `diting-companion.json` preserves BOTH `camera_enabled=True` AND the incremented `last_seq`
