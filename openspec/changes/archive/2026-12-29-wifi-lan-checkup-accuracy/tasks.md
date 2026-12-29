# Tasks: Wi-Fi, RF-stir, LAN, Bonjour, Checkup, Troubleshoot, and Analysis accuracy

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with Wave 2 coverage entries.
- [x] Implement physical-radio RF-stir deduplication in `src/diting/environment.py`.
- [x] Fix Wi-Fi scoring, Beacon IE preservation, security enums, 5 GHz channel-width overlap, Wi-Fi 7 PHY, band-aware `co_channel_count`, and same-BSSID join guard across `_helper.py`, `macos_backend.py`, `tui/scoring.py`, `tui/formatters.py`, `tui/detail_modals.py`, `tui/app.py`, and `capture.py`.
- [x] Fix LAN `bonjour_poller_provider`, NBNS/UPnP name display, `self` Bonjour enrichment, `lan_classify.py` Mac/desktop/Anker rules, concurrent `BonjourPoller` resolution + network reset, layered OUI lookup, and `probe_ssdp()` root-device preference.
- [x] Fix Checkup port-80 banner / ONVIF targets / mesh VAP suppression / distant tracker confidence / 0-mapping UPnP IGD posture, `troubleshoot` idle `tx_rate` + coverage + ZH RSSI/SNR, and `_PerNetworkAcc` neighbor `rf_stir` attribution.
- [x] Add regression tests (`tests/test_wifi_lan_checkup_wave2.py`), run mutation sanity checks, and pass `make check`.
