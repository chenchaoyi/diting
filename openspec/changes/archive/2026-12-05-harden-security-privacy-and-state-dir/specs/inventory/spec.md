## ADDED Requirements

### Requirement: Inventory config SHALL default to `~/.config/diting/aps.yaml` with CWD fallback
When `DITING_INVENTORY` is unset, `resolve_config_path()` SHALL prefer `~/.config/diting/aps.yaml` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./aps.yaml` in CWD when the config-dir file does not exist.

#### Scenario: Existing CWD aps.yaml still loads when config-dir file is absent
- **WHEN** `DITING_INVENTORY` is unset, `~/.config/diting/aps.yaml` does not exist, and `./aps.yaml` exists
- **THEN** `resolve_config_path()` resolves to `./aps.yaml`

#### Scenario: Config-dir aps.yaml wins over CWD aps.yaml
- **WHEN** both `~/.config/diting/aps.yaml` and `./aps.yaml` exist and `DITING_INVENTORY` is unset
- **THEN** `resolve_config_path()` resolves to `~/.config/diting/aps.yaml`
