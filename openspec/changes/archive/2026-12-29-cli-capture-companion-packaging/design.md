# Design: CLI, Capture, Companion & Frozen Packaging Hardening (Wave 7)

## Key Decisions

1. **Importable PyObjC names in `build_frozen.py`**:
   - PyInstaller `--collect-all <name>` resolves Python module specs, not PyPI dist names. Switching to `objc`, `Cocoa`, `Foundation`, `CoreWLAN`, `SystemConfiguration` ensures every PyObjC bridge is actually collected; `tests/test_build_frozen.py` enforces `importlib.util.find_spec(pkg) is not None` for every `--collect-all` target so distribution-name typos cannot silently regress.
2. **Read-only permission probes in `_ensure_helper_ready()`**:
   - `_ensure_helper_ready()` calls `permission.detect_caps(binary)` once and selects read-only `location_status()` / `bluetooth_authorization_status()` when supported, falling back to `has_permission()` / `has_bluetooth_permission()` only on pre-read-only helpers. This preserves splash step granularity and avoids stalling when Bluetooth radio is powered off or zero APs are nearby.
3. **Synchronous bounded teardown in `SessionStore.stop()`**:
   - Sends `SIGTERM`, propagates `PermissionError` as `SessionError` instead of silently marking `"stopped"`, polls up to `timeout` (default 3.0 s) until the PID no longer matches or has exited into zombie (`Z`) state, and escalates to `SIGKILL` (with 1.0 s grace) if still alive.
4. **Gap-free `capture tail -f`**:
   - `SessionStore.tail_lines_with_cursor()` reads bytes in binary mode with `os.fstat` for `(inode, end_of_last_complete_line)` and `errors="replace"` decoding; `_follow_capture()` starts from that exact `(pos, inode)` so lines written between initial tail and follow startup are never dropped.
5. **`stream` flag pre-validation**:
   - Extract `_parse_stream_args()` in `sensors_cmd.py` and invoke it in `_dispatch_stream()` prior to `_resolve_scene_and_lan()` so `--help` and usage errors never trigger CoreWLAN/ARP probes or emit a scene banner.
6. **Direct `releases/latest` redirect fallback**:
   - `update.py:fetch_latest_tag()` tries `api.github.com` first (when `mirror != "ghproxy"`), then iterates `_candidate_urls(LATEST_PAGE_URL, mirror=mirror)` including direct `LATEST_PAGE_URL` so 403 API rate limits fall back cleanly even under `DITING_INSTALL_MIRROR=github`.
