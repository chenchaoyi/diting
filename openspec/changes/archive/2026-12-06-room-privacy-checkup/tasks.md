# Tasks: Room Privacy / Hidden-Camera Checkup

- [x] Author OpenSpec proposal, design, delta specs, and tasks
- [x] Expand `_CAMERA_VENDOR_NEEDLES` in `src/diting/lan_classify.py`
- [x] Implement `src/diting/camera_checkup.py` (ONVIF WS-Discovery, bounded camera port probes, LAN/Wi-Fi camera assessment, runner & JSON serializer)
- [x] Implement `src/diting/cli/checkup_cmd.py` and register `checkup` in `registry.py`, `main.py`, `cli/__init__.py`, and `i18n.py`
- [x] Update `tests/TESTING.md`, `docs/zh/TESTING.md`, `README.md`, and `docs/zh/README.md`
- [x] Add unit & CLI tests in `tests/test_camera_checkup.py` and update `tests/test_cli.py`
- [x] Validate OpenSpec, archive `room-privacy-checkup`, and pass full `make check`
