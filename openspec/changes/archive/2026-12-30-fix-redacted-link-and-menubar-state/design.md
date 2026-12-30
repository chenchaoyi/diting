# Design

- **Canonical association predicate**: Match `EventLogger.emit_connection_update` (`is_assoc = conn is not None`) across `CaptureEngine.snapshot_status`, `CaptureEngine._wifi_consumer`, and `DitingApp`.
- **TUI/Daemon outage coexistence**: Instantiate `OutageTracker(None if self._daemon_active else OutageStore())` in `DitingApp` so a concurrent interactive TUI session never double-appends outage episodes to `diting-outages.jsonl`.
- **Menu Bar state paths**: Resolve `DITING_COMPANION_STATE`, `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME` / `~/.config/diting/diting-companion.json`, and legacy `~/.diting/companion.json`, accepting `"channel"` (canonical) and `"channel_id"` (fallback).
