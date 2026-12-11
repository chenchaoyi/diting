## Why

Round 7 convergence auditing caught two Round 6 regressions (missing `DitingApp._apply_companion_sink` method and swapped `WiFiAssociate.swift` outer exit codes) plus a latent `probe_ssdp(timeout_s=...)` kwarg mismatch in `LANInventoryPoller` and several gateway/installer/README/registry polish items.

## What Changes

- Extract `DitingApp._apply_companion_sink(self, sink)` from `_reload_companion()` so HTTP 403 revocation and external unpair detach cleanly without raising `AttributeError`.
- Align `WiFiAssociate.swift` outer exit codes with the canonical contract (`5=enterprise_unsupported`, `6=cancelled`, `7=auth_failed`, `8=ssid_not_found`).
- Fix `LANInventoryPoller` to pass `listen_s=self._ssdp_timeout_s` to `lan_probes.probe_ssdp`.
- Validate `parsed.port` (`1 <= port <= 65535`) inside `gateway_audit.is_lan_http_url()`.
- Harden `install.sh` (`|| true` in `detect_locale`) and `scripts/package_release.sh` (escape `\$1`).
- Sync `README.md`, `docs/zh/README.md`, and `src/diting/cli/registry.py` with the actual CLI surface and default `opaque` push privacy mode.
