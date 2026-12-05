## 1. Implementation

- [x] 1.1 Update `tests/TESTING.md` and `docs/zh/TESTING.md` with mobile feedback and LAN snapshot test entries.
- [x] 1.2 Extend `companion/protocol` (`messages.py`, `_schema_spec.py`, `events_schema.py`, `_generate.py`) and regenerate canonical artifacts.
- [x] 1.3 Extend `FamiliarityStore` with `trusted`/`muted_until`, wire `PushPolicy` mute suppression, `CompanionSink.offer_silent()`, and `apply_feedback_command()`.
- [x] 1.4 Extend `CameraSessionDriver` / `companion/runtime.py` to handle feedback commands and add `companion/lan_bridge.py` wired into `tui/app.py` and `capture.py`.
- [x] 1.5 Add unit tests in `tests/test_companion_feedback_and_lan.py`, validate & archive OpenSpec, and pass `make check`.
