# Change: Privacy-safe offline `stable_id`, `diting replay`, and `diting troubleshoot`

## Why

1. Offline `diting analyze` population and top-contributor rankings currently reconstruct BLE device identities from coarse serialized fields (`vendor` / `name`), because raw non-Apple manufacturer payloads and MiBeacon service-data IDs are deliberately withheld from JSONL logs. A local, per-host salted truncated HMAC (`stable_id`) preserves full per-device accuracy across sessions without writing raw MACs or payloads to disk.
2. Users reviewing recorded captures or debugging live Wi-Fi pain points lack focused scenario workflows — replaying a recorded JSONL timeline chronologically (`diting replay`) and running targeted symptom diagnostics (`diting troubleshoot <zoom|slow|roam>`).

## What Changes

- Add local salted truncated HMAC-SHA256 `stable_id` generation (`src/diting/familiarity.py:stable_id_for_key`, `FamiliarityStore.stable_id_for`, `0600` local salt file alongside the familiarity store), stamp `stable_id` on BLE/LAN JSONL events when a familiarity store is wired, mark `"stable_id"` in `LOCAL_ONLY_FIELDS` (never leaves the host over companion wire), prefer `stable_id` in `analysis/parsing.py:_ble_stable_key()`, and scrub `stable_id` under `--anonymize`.
- Add canonical CLI verb `replay` (`src/diting/cli/replay_cmd.py`): chronological timeline playback of a JSONL log with `--speed`, `--type`, `--limit`, `--no-delay`, and `--json`, keeping offline startup free of `MacOSWiFiBackend` and scene probes.
- Add canonical CLI verb `troubleshoot` (`src/diting/cli/troubleshoot_cmd.py`): scenario-guided diagnostic checks for `zoom`, `slow`, and `roam` against either `--log <PATH>` (offline) or a one-shot live snapshot, supporting `--json` structured verdicts (`ok` / `warn` / `critical`) and localized EN/ZH output.
- Register `replay` and `troubleshoot` in `cli/registry.py`, `cli/main.py`, `README.md`, `docs/zh/README.md`, `i18n.py`, `tests/TESTING.md`, and `docs/zh/TESTING.md`.

## Impact

- Affected specs: `cli`, `event-log`, `analyze`
- Affected code: `src/diting/familiarity.py`, `src/diting/event_log.py`, `src/diting/companion/protocol/events_schema.py`, `src/diting/analysis/parsing.py`, `src/diting/analysis/anonymize.py`, `src/diting/cli/replay_cmd.py`, `src/diting/cli/troubleshoot_cmd.py`, `src/diting/cli/registry.py`, `src/diting/cli/main.py`, `src/diting/cli/__init__.py`, `src/diting/i18n.py`, `README.md`, `docs/zh/README.md`
