## ADDED Requirements

### Requirement: Familiarity store SHALL default to `~/.config/diting/` with CWD fallback and `0600` atomic writes
When `DITING_FAMILIARITY_STORE` is unset, `default_store_path()` SHALL resolve to `~/.config/diting/diting-familiarity.json` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./diting-familiarity.json` in CWD when the config-dir file does not exist. `FamiliarityStore.flush()` SHALL atomically write the store file with mode `0600` using a unique temporary file in the same directory.

#### Scenario: Fresh familiarity store defaults to config dir with 0600 permissions
- **WHEN** `DITING_FAMILIARITY_STORE` is unset and no legacy CWD file exists
- **THEN** `default_store_path()` resolves to `~/.config/diting/diting-familiarity.json` and `flush()` persists it atomically with `0600` permissions
