## ADDED Requirements

### Requirement: Scenes config SHALL default to `~/.config/diting/scenes.yaml` with CWD fallback
When `DITING_SCENES_FILE` is unset, `resolve_scenes_path()` SHALL prefer `~/.config/diting/scenes.yaml` (respecting `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME`), falling back to an existing `./scenes.yaml` in CWD when the config-dir file does not exist.

#### Scenario: Existing CWD scenes.yaml still loads when config-dir file is absent
- **WHEN** `DITING_SCENES_FILE` is unset, `~/.config/diting/scenes.yaml` does not exist, and `./scenes.yaml` exists
- **THEN** `resolve_scenes_path()` resolves to `./scenes.yaml`
