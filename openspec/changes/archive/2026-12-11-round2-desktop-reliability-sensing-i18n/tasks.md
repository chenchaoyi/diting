# Tasks

- [x] Fix Textual `Animator` deadlock in `tests/test_tui_quit_reliability.py` and harden `DitingApp` timer/poller/reload/unmount lifecycles in `src/diting/tui/app.py`.
- [x] Fix CLI subprocess/task/file lifecycle leaks across `sensors_cmd.py`, `setup_cmd.py`, `analyze_cmd.py`, and `capture_cmd.py`.
- [x] Fix BLE unnamed cluster isolation, spawn-stop subprocess termination, peripheral device classes, and `xiaomi`/`eddystone`/`microsoft_cdp`/`bthome` decoders.
- [x] Improve LAN ping sweep speed (`-i 0.2`), UPnP XML buffer size, mDNS hostname search, HTTP/RTSP multi-chunk reads, IPv6 ULA Fake-IP detection, HTTP camera banner word boundaries, and `FEEC`/`FE65` trackers.
- [x] Keep `troubleshoot --json` stable English, fix `checkup` Fake-IP display when DNS latency is None, and add missing ZH catalog entries in `i18n.py`.
- [x] Add regression tests in `tests/test_round2_reliability_and_sensing.py`, update `tests/TESTING.md` and `docs/zh/TESTING.md`, and pass `make check`.
