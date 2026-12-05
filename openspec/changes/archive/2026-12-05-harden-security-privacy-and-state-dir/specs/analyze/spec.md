## ADDED Requirements

### Requirement: Anonymization SHALL cover all sensitive event fields, prose, private IP ranges, and output modes
When `--anonymize` is active, redaction SHALL leave no sensitive identifiers across `--for-llm`, `--json`, plain terminal rendering, or `--raw` scrubbed JSONL:
- IP anonymization SHALL redact RFC 1918, CGNAT (`100.64.0.0/10`), link-local (`169.254.0.0/16`), and identifying IPv6 addresses (including link-local, ULA, and non-public-DNS global IPv6), while preserving well-known public DNS IPs (`1.1.1.1`, `8.8.8.8`, `114.114.114.114`, etc.) verbatim.
- `scrub_event` SHALL redact both `addresses` and `addrs` IP lists, `location` / `previous_location` / `new_location` (`LOC_N`), `nbns_name` / `upnp_friendly_name`, and nested `insight.detail` dicts or strings.
- `render_markdown`, `render`, and `report_to_dict` SHALL redact insight titles/details/TODOs, `stir_locations`, `network_changes`, `associations`, `connection_quality`, `per_network`, and `top_contributors` when an `Anonymizer` is supplied.
- Running `diting analyze <log> --anonymize` without `--for-llm` (including with `--json`) SHALL apply the anonymizer rather than silently ignoring the flag; under `--json`, the handle mapping SHALL print to `stderr` so `stdout` remains valid JSON.
- `scripts/scrub_capture.py` SHALL reuse the canonical field table from `diting.analyze` rather than maintaining a diverging copy.

#### Scenario: Bonjour addresses list, rf_stir location, and insight detail are scrubbed
- **WHEN** `scrub_event` processes `bonjour_service_seen` (`addresses`), `rf_stir` (`location`), and `insight` (`detail` dict containing `ssid`, `bssid`, `identifier`)
- **THEN** none of the raw IPs, room names, SSIDs, BSSIDs, or identifiers survive in the scrubbed output

#### Scenario: CGNAT and IPv6 addresses are redacted while public DNS survives
- **WHEN** `Anonymizer.map("ip", ...)` is called on `100.64.12.34`, `169.254.10.20`, `fe80::1%en0`, `fd12::1`, and `1.1.1.1`
- **THEN** the first four receive `IP_N` handles and `1.1.1.1` passes through unchanged

#### Scenario: Markdown and plain/JSON reports redact insight details and work without --for-llm
- **WHEN** `diting analyze <log> --anonymize` or `diting analyze <log> --json --anonymize` runs on a log with network changes and private IPs in insight details
- **THEN** raw SSIDs, BSSIDs, locations, and private IPs are absent from the rendered report / JSON stdout, and the mapping is printed to terminal (`stderr` for `--json`)
