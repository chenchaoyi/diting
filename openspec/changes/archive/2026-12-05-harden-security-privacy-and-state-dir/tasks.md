# Tasks: harden-security-privacy-and-state-dir

- [x] Update `tests/TESTING.md` and `docs/zh/TESTING.md` with test coverage rows for LAN probe SSRF/NBNS hardening, complete `--anonymize` redaction, private state directory resolution (`~/.config/diting/` + CWD fallback), `0600`/`0700` atomic persistence, and split companion `.seq` cursor.
- [x] Harden `src/diting/lan_probes.py` and `src/diting/lan.py`: UPnP `LOCATION` URL/IP/scheme/redirect/proxy/DTD validation + concurrency semaphore, and RFC 1002 NBNS `QDCOUNT` / `txn_id` / source-IP verification.
- [x] Fix `--anonymize` across `src/diting/analyze.py`, `src/diting/cli.py`, and `scripts/scrub_capture.py`: `addresses`/`addrs`, `location`, `insight.detail` dicts & prose, CGNAT/link-local/IPv6, `--json` & plain terminal `--anonymize`, and single-source-of-truth scrubbing.
- [x] Add `src/diting/paths.py` and migrate `diting-companion.json`, `diting-familiarity.json`, `aps.yaml`, `scenes.yaml` defaults to `~/.config/diting/` with CWD fallback; enforce `0600`/`0700` atomic writes on sensitive files (`event_log.py`, `sessions.py`, `familiarity.py`, `companion/state.py`); split `last_seq` into a channel-scoped sibling `.seq` file.
- [x] Add unit + regression tests for all hardened behaviours and verify mutation sanity (confirm tests fail when guards are weakened).
- [x] Update bilingual user/security docs (`README.md`, `docs/zh/README.md`, `SECURITY.md`, `i18n.py` if needed) to reflect `~/.config/diting/` defaults and hardened privacy behaviour.
- [x] Archive the OpenSpec change (`openspec archive harden-security-privacy-and-state-dir --yes`) and verify `make check` passes completely.
