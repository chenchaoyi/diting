<sub>**English** · [中文](zh/agents.md)</sub>

# diting for agents

`diting`'s command line is the agent-facing surface. Every inspection and control verb is JSON-first — pure JSON on `stdout`, human prose and structured errors on `stderr` — and exits deterministically so an agent or script never scrapes help text or parses ASCII tables.

Bare `diting` launches the interactive TUI for a human at a terminal. Everything below is for automation.

## Discover the surface first

```bash
diting capabilities --json
```

returns a self-describing manifest built directly from the CLI parser table (`src/diting/cli/registry.py`):

```json
{
  "schema_version": 1,
  "exit_code_convention": {"0": "success", "1": "runtime error", "2": "usage error"},
  "deprecated_aliases": {"once": "status", "watch": "stream", "monitor": "stream"},
  "commands": [
    {
      "name": "status",
      "summary": "print the current connection + permission snapshot and exit",
      "output": "json-object",
      "exit_codes": {"0": "associated", "1": "not associated", "2": "usage error"},
      "flags": [{"name": "--json", "type": "bool", "default": false, "repeatable": false}]
    }
  ]
}
```

`commands[].output` is one of `json-object` (one JSON document on `stdout`), `json-lines` (newline-delimited JSONL, one object per line), or `text`. Re-read `capabilities --json` whenever `schema_version` increments.

## All 18 canonical commands

| Command | `--json` / stream output | Use it to |
|---|---|---|
| `diting status [--json]` | `json-object` | read the current Wi-Fi association + permission snapshot once (exits `1` when disassociated; JSON payload remains complete) |
| `diting scan [--wifi] [--ble] [--lan] [--mdns] [--duration D] [--json]` | `json-object` | take a one-shot multi-sensor snapshot keyed by requested sensor (`wifi`, `ble`, `lan`, `mdns`) |
| `diting stream [--sensors …] [--duration D] [--out FILE] [--notify]` | `json-lines` | stream live canonical JSONL events (`wifi,latency,rf` by default; `--sensors all` adds `ble,lan,mdns`) |
| `diting calibrate [--duration SECS]` | `text` | record an empty-room RSSI variance baseline (`./diting-baseline.json`) |
| `diting analyze [PATH ...] [--since D] [--for-llm] [--anonymize] [--raw] [--json]` | `json-object` | post-process captured JSONL logs into rule-based fault diagnostics and multi-day temporal/population insights |
| `diting replay [PATH ...] [--type TYPES] [--limit N] [--no-delay] [--json]` | `json-lines` | replay recorded JSONL logs chronologically with optional event-type filtering |
| `diting troubleshoot <zoom\|slow\|roam> [--log PATH] [--json]` | `json-object` | run scenario-guided Wi-Fi link diagnosis (`{scenario, source, verdict, checks, recommendations}`) |
| `diting checkup [--no-ports] [--no-wifi] [--no-ble] [--no-gateway] [--duration D] [--json]` | `json-object` | run an explicit room hidden-camera, BLE personal-tracker, and router UPnP/NAT-PMP/DNS security audit |
| `diting outages [--days N] [--raw] [--json]` | `json-object` | query recorded Wi-Fi, gateway, and WAN outage intervals and trailing uptime percentage |
| `diting history [--since D] [--category …] [--search Q] [--markdown] [--json]` | `json-object` | query unified chronological outages and network, device, and security activity |
| `diting devices [list\|trust\|flag\|reset\|trust-active] [ID] [--unconfirmed] [--json]` | `json-object` | review online & 7-day LAN/BLE devices and mutate `confirmed` / `suspicious` / `unconfirmed` trust state |
| `diting report [--days N] [--markdown] [--json]` | `json-object` | compute the 7-day network stability score (`0–100`), ISP/router/Wi-Fi fault attribution, peak jitter window, and newcomer dwell digest |
| `diting companion <pair\|status\|unpair\|camera> [--relay URL] [--json]` | `json-object` | inspect or manage `diting-mobile` E2EE pairing state, relay queue health, and remote-camera opt-in |
| `diting daemon <status\|start\|stop\|restart\|install\|uninstall\|logs\|run> [--json]` | `json-object` | manage or query the user-level `launchd` 24x7 background sentinel (`dev.ccy.diting.daemon`) |
| `diting capture <start\|list\|status\|stop\|tail> [--name NAME] [--sensors …] [--json]` | `json-object` / `json-lines` | manage detached named background capture sessions under `~/.diting` (`DITING_STATE_DIR`) |
| `diting setup [--json]` | `json-object` | probe (non-blocking under `--json`) or interactively drive macOS Location, Bluetooth, and Notification grants |
| `diting update [--check] [--json]` | `json-object` | check `{current, latest, update_available}` under `--json` or upgrade in place (Homebrew-aware) |
| `diting capabilities [--json]` | `json-object` | emit the machine-readable CLI surface manifest |

`--duration` (`scan`, `stream`, `checkup`, `capture`, `daemon run`) and `--since` (`analyze`) share one duration grammar: bare seconds (`30`) or `<int>` with `s` / `m` / `h` / `d` (`45s`, `5m`, `2h`, `7d`).

## Contracts you can rely on

- **`stdout` is pure JSON.** Under `--json` (and on `stream`), `stdout` carries machine-parsable JSON only. Every scene banner, progress hint, and deprecation notice goes to `stderr`. Pipe straight into `jq`.
- **Errors are structured and traceback-free.** Failed `--json` runs write `{"error": "<message>", "code": <int>}` to `stderr` and exit with `<int>`. Python tracebacks are suppressed unless `DITING_DEBUG=1` is set.
- **Exit codes are deterministic.** `0` success · `1` runtime / sensor / unassociated state · `2` usage error (bad flag, bad duration, unknown subcommand).
- **JSON keys are locale-stable English.** Passing `--lang zh` or `DITING_LANG=zh` localizes human prose only; JSON keys and enum tokens stay English.

## Common agent patterns

Discover capabilities and check permission + link readiness first:

```bash
diting capabilities --json | jq -r '.commands[].name'
diting setup --json        # {"location":true,"bluetooth":true,"notifications":true,"ready":true}
diting status --json | jq '{ssid: .connection.ssid, bssid: .connection.bssid, rssi: .connection.rssi_dbm}'
```

Diagnose a user complaint ("Zoom keeps freezing" / "Wi-Fi feels slow"):

```bash
diting troubleshoot zoom --json | jq '{verdict, checks, recommendations}'
diting outages --days 7 --json | jq '{uptime_pct, count, outages: .outages[:5]}'
diting report --days 7 --json | jq '{score, grade, attribution, peak_issue_window}'
```

Run a room privacy and router security audit:

```bash
diting checkup --json | jq '{
  verdict,
  cameras: (.lan_findings | length),
  trackers: (.ble_findings | length),
  upnp_mappings: (.gateway_audit.upnp_mappings | length),
  dns_hijacked: .gateway_audit.dns_hijack_detected
}'
```

Manage a detached full-sensor capture session and analyze it later:

```bash
diting capture start --name nightwatch --sensors all --json
diting capture status --name nightwatch --json
diting capture stop --name nightwatch --json
diting analyze "$(diting capture status --name nightwatch --json | jq -r .capture_path)" --json | jq '.insights'
```

Inspect or control the 24x7 background daemon and mobile companion bridge:

```bash
diting daemon status --json
diting companion status --json
```

## Permissions (`diting.app`)

macOS gates unredacted Wi-Fi SSID/BSSID behind Location Services and BLE scanning behind Bluetooth authorization on an `.app` bundle (`diting.app`). Always run `diting setup --json` before assuming empty SSIDs mean hidden networks:

- `"ready": true` — Location and Bluetooth are authorized.
- `"ready": false` — ask the human operator to run `diting setup` (or click Allow in `diting.app`); macOS TCC forbids silent programmatic self-authorization. Official notarized Developer ID releases preserve these grants across `diting update` and `brew upgrade`.

## Deprecated aliases

`once` (`→ status`), `watch` (`→ stream`), and `monitor` (`→ stream`) remain wired for backward compatibility, printing one deprecation line to `stderr` before forwarding. Always target the canonical verb names from `capabilities --json`.
