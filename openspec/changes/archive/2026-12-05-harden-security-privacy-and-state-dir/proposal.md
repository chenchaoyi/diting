# Proposal: Harden LAN probes, anonymizer, and local state persistence

## Why

A source-level security and privacy audit of `diting` surfaced three P0 classes of defects on the desktop path:

1. **Active LAN probe attack surface (`lan_probes.py`, `lan.py`)**:
   - SSDP `LOCATION` URLs from untrusted LAN peers are passed directly to `urllib.request.urlopen()` without scheme/IP validation or redirect blocking, permitting SSRF to arbitrary hosts / cloud metadata (`169.254.169.254`), `file://` local file reads, 30x redirect bypasses, XML internal DTD entity expansion, and unbounded concurrent fetches.
   - NBNS Status Response parsing hard-coded a question section even when `QDCOUNT=0` (RFC 1002 §4.2.18), failing on real Windows/Samba/NAS responders, and did not verify response `txn_id` or source IP.
2. **Incomplete `--anonymize` redaction (`analyze.py`, `cli.py`, `scripts/scrub_capture.py`)**:
   - `scrub_event()` checked `"addrs"` instead of `"addresses"`, leaking 100% of Bonjour IP lists.
   - `rf_stir` `location` names, `insight.detail` dicts/prose, CGNAT (`100.64.0.0/10`), link-local (`169.254.0.0/16`), and IPv6 addresses escaped redaction.
   - `--anonymize` was silently ignored outside `--for-llm` (e.g. plain stdout and `--json`), and `scripts/scrub_capture.py` drifted as a separate scrubber.
3. **State file CWD pollution, loose permissions, and cross-process overwrites (`paths.py`, `companion/state.py`, `familiarity.py`, `network.py`, `scenes_config.py`, `event_log.py`, `sessions.py`)**:
   - Default config/state files (`diting-companion.json`, `diting-familiarity.json`, `aps.yaml`, `scenes.yaml`) wrote into the current working directory (polluting unrelated repos) instead of `~/.config/diting/`.
   - Sensitive local files (JSONL captures, familiarity store, session records, `~/.diting/` directories) lacked `0600`/`0700` permissions or race-free atomic writes.
   - `PairingState.next_seq()` rewrote the entire `diting-companion.json` non-atomically, allowing a running monitor/TUI process to overwrite `camera_enabled: true` written by another CLI process.

## What Changes

- **LAN probe hardening**:
  - Validate UPnP `LOCATION` URLs (`http`/`https` only, RFC 1918 IPv4 literal, must match SSDP sender IP when provided, no credentials/loopback/link-local/multicast/public hosts), disable redirects and proxies via a custom `OpenerDirector` without `FileHandler`/`FTPHandler`, reject XML DTD/entity declarations (`<!DOCTYPE` / `<!ENTITY` + expat `EntityDeclHandler`), and cap SSDP responses and concurrent UPnP fetches with an `asyncio.Semaphore`.
  - Fix NBNS response parsing to honour RFC 1002 `QDCOUNT` (supporting both `QDCOUNT=0` and `QDCOUNT=1`), check QR/ANCOUNT/NBSTAT type and `RDLENGTH` bounds, and verify source IP + `txn_id` in `_nbns_one`.
- **Unified leak-free anonymizer**:
  - Extend IP sensitivity detection beyond RFC 1918 to CGNAT (`100.64.0.0/10`), link-local (`169.254.0.0/16`), and identifying IPv6 addresses while keeping public DNS IPs verbatim.
  - Scrub both `addresses` and `addrs`, `location` fields (`LOC_N`), `nbns_name`/`upnp_friendly_name`, nested `insight.detail` dicts, and free-text insight titles/details/TODOs via `Anonymizer.scrub_text()`.
  - Apply `--anonymize` consistently across `--for-llm`, `--json`, and plain terminal output (printing the mapping to `stderr` in `--json` mode so stdout stays valid JSON).
  - Unify `scripts/scrub_capture.py` with `diting.analyze`'s field definitions and scrubbing logic.
- **Private state directory & split companion sequence cursor**:
  - Introduce `src/diting/paths.py` resolving `aps.yaml`, `scenes.yaml`, `diting-familiarity.json`, and `diting-companion.json` under `~/.config/diting/` (overridable via `DITING_CONFIG_DIR` / `XDG_CONFIG_HOME` or per-file env vars), with automatic backward-compatible read fallback to an existing `./<file>` in CWD when the `~/.config/diting/` file does not exist.
  - Enforce `0600` file / `0700` directory permissions and unique-temp-file atomic writes on sensitive local files (`diting-companion.json`, `.seq`, `diting-familiarity.json`, JSONL event logs, and `~/.diting/` sessions/captures).
  - Split `PairingState`'s monotonic `last_seq` cursor into a dedicated sibling `.seq` file (channel-scoped + `fcntl.flock` serialized) so `next_seq()` never rewrites `diting-companion.json` and concurrent `camera_enabled` changes cannot be lost.

## Surfaces

- **Desktop (Python)**: `src/diting/lan_probes.py`, `src/diting/lan.py`, `src/diting/analyze.py`, `src/diting/cli.py`, `src/diting/paths.py`, `src/diting/companion/state.py`, `src/diting/companion/runtime.py`, `src/diting/familiarity.py`, `src/diting/network.py`, `src/diting/scenes_config.py`, `src/diting/event_log.py`, `src/diting/sessions.py`, `scripts/scrub_capture.py`.
- **Helper (Swift)**: Unchanged.
- **Relay (CF Worker)**: Unchanged.
- **Mobile (`diting-mobile`)**: Unchanged (no wire protocol changes).

## Non-goals

- Companion protocol / Relay / remote camera E2E fixes (tracked in Phase 1D).
- Desktop TUI / `latency_spike` / `FamiliarityStore` key collapse / mDNS meta-query fixes (tracked in Phase 1B).
- Automatic migration/deletion of pre-existing CWD files (existing CWD files remain supported via fallback until the user moves them).
