# Design: Test Hygiene, Bidirectional Governance & Core Sensing/SLA Coverage

## Decisions

1. **Bidirectional `TESTING.md` AST verification**: `scripts/check_test_architecture.py` parses every `test_<suite>.py` and `test_<suite>.py::test_<fn>` token in `tests/TESTING.md` and `docs/zh/TESTING.md`, failing closed when a documented suite or test function no longer exists on disk, and classifying all gate suites (`test_i18n.py`, `test_workflow_gates.py`, `test_sync_protocol.py`, `test_build_frozen.py`) under Layer `G`.
2. **Interval-overlapping daily outage buckets & `ended >= cutoff` retention**: `OutageStore.read_recent()` keeps any `OutageRecord` whose `ended_at >= cutoff`, and `build_weekly_report` indexes each `OutageRecord` into every calendar day overlapped by `[max(cutoff_utc, started_at), min(ref_utc, ended_at)]`, passing `[day_start, day_end]` into `summarize_outages` so cross-midnight outages split exact seconds across each day.
3. **Normalize-before-redaction in `_dynamic_store.py`**: Applying `normalize_bssid(raw_b)` before comparing against `_REDACTED_BSSID` (`02:00:00:00:00:00`) blocks unpadded `"2:0:0:0:0:0"` and uppercase variants in `CachedScanRecord`, while `type(ch) is int and ch > 0` excludes `bool`.
4. **1:1 IPv4 ownership in `LANInventoryPoller`**: When ARP assigns `ip` to `mac_lc`, any existing `_state` entry under a different MAC still holding `ip` is evicted (emitting `LANHostLeftEvent` for regular hosts) so DHCP lease reuse or gateway MAC swaps never leave duplicate-IP or dual-`is_gateway` rows.
