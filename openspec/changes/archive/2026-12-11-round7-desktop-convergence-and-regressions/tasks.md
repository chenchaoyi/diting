## Tasks

- [x] Extract `DitingApp._apply_companion_sink(self, sink)` from `_reload_companion()`.
- [x] Fix `WiFiAssociate.swift` outer exit-code switch (`5/6/7/8`).
- [x] Fix `LANInventoryPoller` to pass `listen_s=self._ssdp_timeout_s` to `lan_probes.probe_ssdp`.
- [x] Validate port bounds inside `gateway_audit.is_lan_http_url()`.
- [x] Guard `install.sh` `detect_locale()` and escape `\$1` in `scripts/package_release.sh`.
- [x] Sync `README.md`, `docs/zh/README.md`, and `src/diting/cli/registry.py`.
- [x] Add regression tests in `tests/test_round7_convergence_regressions.py` and update `tests/TESTING.md` / `docs/zh/TESTING.md`.
