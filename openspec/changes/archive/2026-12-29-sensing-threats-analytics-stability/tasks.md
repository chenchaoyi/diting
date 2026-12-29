# Tasks: Sensing, Threat/Insight Accuracy & 24x7 Stability

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with Wave 6 coverage entries.
- [x] Fix `camera_checkup.py` AirPods Find My `0x12` false positives and enrich `diting scan --lan` human output in `sensors_cmd.py`.
- [x] Fix `ble.py` 10-min re-arrival cooldown, negative `seen_for_seconds` clamp, short Find My cluster guard, and layered OUI loading; wire `ThreatEngine.observe_active_ble()` and type guards.
- [x] Fix `insights.py` `network_change` grace filtering, `event_log.py` redacted `bssid=None` association handling, rotation `session_meta` replay, and `ble:vn:` `stable_id` exclusion.
- [x] Fix `latency.py` non-blocking DNS + WAN IP history reset, `familiarity.py` `_io_lock` + corrupt `last_seen` pruning + type guards, `oui.py`/`network.py` layered OUI + non-dict guard, and `analysis/aggregators.py`/`render.py` (`source_rank` + BLE glossary).
- [x] Add regression tests in `tests/test_sensing_analytics_stability_wave6.py`, run mutation sanity checks, and pass `make check`, ZH `pytest`, and regression snapshots.
