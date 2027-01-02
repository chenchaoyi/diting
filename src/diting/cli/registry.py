"""Declarative CLI command registry, usage, help, and capabilities manifest."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone

from ..i18n import t

def _denied_hint() -> str:
    return t(
        "WARNING: SSID and BSSID are hidden. CoreWLAN is redacted by Location\n"
        "         Services and neither diting.app nor SCDynamicStore returned\n"
        "         them. Run `diting setup` to grant Location Services to\n"
        "         diting.app, or see README's macOS 26 caveats section.\n"
    )


def _fallback_hint() -> str:
    return t("note: SSID/BSSID via SCDynamicStore fallback (CoreWLAN is redacted).\n")


def _fmt(value: object, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value}{suffix}"



# ---------- capabilities (machine-readable manifest) ----------

def _run_capabilities(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("capabilities"), end="")
        return
    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if rest:
        _emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="capabilities", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    manifest = _capabilities_manifest()
    if json_mode:
        print(json.dumps(manifest, ensure_ascii=False))
        return
    # Pretty form — the same data, human-readable.
    print(f"diting capabilities (schema_version {manifest['schema_version']})")
    print()
    print("exit codes: " + " · ".join(
        f"{k} {v}" for k, v in manifest["exit_code_convention"].items()
    ))
    if manifest["deprecated_aliases"]:
        print("deprecated aliases: " + ", ".join(
            f"{k} → {v}" for k, v in manifest["deprecated_aliases"].items()
        ))
    print()
    for c in manifest["commands"]:
        flags = " ".join(f["name"] for f in c["flags"])
        print(f"  {c['name']:<14} {c['summary']}")
        if flags:
            print(f"  {'':<14}   flags: {flags}  [output: {c['output']}]")



def _iso(ts: datetime) -> str:
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _emit_cli_error(msg: str, *, json_mode: bool, code: int = 2) -> None:
    """Write a CLI error message to stderr, as structured JSON when ``--json``
    is active or plain text otherwise."""
    if json_mode:
        print(json.dumps({"error": msg, "code": code}, ensure_ascii=False), file=sys.stderr)
    else:
        print(msg, file=sys.stderr)


def _pop_arg_value(args: list[str], flag: str) -> tuple[bool, str | None]:
    """Pop ``--flag value`` or ``--flag=value`` from ``args`` in place.

    Returns ``(present, value)`` so callers can distinguish an omitted flag
    ``(False, None)`` from a flag passed without a value ``(True, None)``.
    """
    for i, a in enumerate(args):
        if a == flag:
            if i + 1 < len(args):
                value = args[i + 1]
                del args[i:i + 2]
                return True, value
            del args[i]
            return True, None
        if a.startswith(flag + "="):
            value = a.split("=", 1)[1]
            del args[i]
            return True, value
    return False, None


def _arg_value(args: list[str], flag: str) -> str | None:
    """Pop ``--flag value`` from ``args`` in place; return the value or None."""
    _present, value = _pop_arg_value(args, flag)
    return value



# ---------- entry ----------

def _usage() -> str:
    """The top-level `--help` text.

    CLI usage / help is English-only by design: it is developer- and
    agent-facing (CLI help and `--json` output are conventionally
    English), and a previous bilingual version had silently drifted to
    English-only. Runtime user-facing prose and error messages remain
    fully localized via ``t()``."""
    return (
        "usage: diting [GLOBAL OPTS] [SUBCOMMAND [SUBCOMMAND OPTS]]\n"
        "\n"
        "Default (no SUBCOMMAND): launch the TUI dashboard.\n"
        "\n"
        "Subcommands (run `diting SUBCOMMAND --help` for details):\n"
        "  status        print the current connection snapshot and exit  [--json]\n"
        "  scan          one-shot Wi-Fi / BLE sensor snapshot  [--wifi --ble --json]\n"
        "  stream        headless canonical-JSONL event stream (long-runs)\n"
        "                  flags: --duration D  --out FILE  --notify  --gateway IP\n"
        "  calibrate     record an empty-room RSSI baseline (default 300 s)\n"
        "  analyze       read a JSONL log, print rule-based insights  [--json]\n"
        "                  (newest diting-*.jsonl in cwd when no PATH given)\n"
        "  replay        replay a recorded JSONL log chronologically  [--json]\n"
        "  troubleshoot  scenario-guided diagnostics (zoom / slow / roam)  [--json]\n"
        "  checkup       room privacy, BLE tracker & gateway security audit  [--json]\n"
        "  outages       show recorded Wi-Fi / gateway / WAN outage history  [--days N --raw --json]\n"
        "  history       browse unified historical outages & network/device/security events  [--since D --json]\n"
        "  devices       review online/7d devices & confirm or flag trust state  [--unconfirmed --json]\n"
        "  notify        configure notification mode, pause, quiet hours & channels  [--json]\n"
        "  report        7-day network stability, jitter pattern & newcomer digest  [--days N --markdown --json]\n"
        "  companion     manage diting-mobile pairing (pair / status / unpair / camera)  [--json]\n"
        "  daemon        manage the 24x7 background sentinel (status / start / stop / install)  [--json]\n"
        "  capture       manage a detached named long watch  [--json]\n"
        "                  actions: start / list / status / stop / tail\n"
        "  setup         drive + verify the macOS TCC permission grants  [--json]\n"
        "  update        check for / install the latest release  [--check --json]\n"
        "  capabilities  machine-readable manifest of the CLI surface  [--json]\n"
        "\n"
        "Automation: status / scan / analyze / replay / troubleshoot / checkup /\n"
        "outages / history / devices / notify / report / companion / daemon / capture / setup / update / capabilities accept --json for\n"
        "machine-readable output (JSON keys are stable English; chrome goes to\n"
        "stderr); stream / capture emit canonical JSONL. Run\n"
        "`diting capabilities --json` to discover the full surface. Exit codes:\n"
        "0 ok · 1 runtime error (incl. status when not associated) · 2 usage error.\n"
        "Deprecated aliases: once → status · watch → stream · monitor → stream\n"
        "\n"
        "Global options:\n"
        "  --lang L                interface language: en or zh\n"
        "                          (env: DITING_LANG; else system locale)\n"
        "  --log [PATH]            also write JSONL while TUI runs; no path =\n"
        "                          ./diting-YYYYMMDD-HHMMSS.jsonl in cwd. Same\n"
        "                          schema as `diting stream`; append-mode +\n"
        "                          line-flushed so events survive Ctrl+C\n"
        "                          (env: DITING_LOG=PATH or =auto)\n"
        "  --notify                raise OS banners on anomaly events while\n"
        "                          TUI runs (also accepted by `stream`)\n"
        "  --no-companion          don't forward events to a paired phone this\n"
        "                          run — self-test without push spam (same as\n"
        "                          env DITING_COMPANION=0). Pairing is untouched\n"
        "  --scene SCENE           home / office / public / audit (default home)\n"
        "                          sets sensitivity defaults for the environment;\n"
        "                          tags JSONL session_meta + LLM bundle context\n"
        "                          (env: DITING_SCENE)\n"
        "  --ble-presence-gate D   override the scene's BLE presence gate.\n"
        "                          Anonymous BLE adverts must be observed for at\n"
        "                          least D (e.g. 5s, 30s, 2m) before emitting\n"
        "                          events; 0 disables the gate. Wins over scene\n"
        "                          default (home=5s / office=15s / public=30s /\n"
        "                          audit=0s). Named + connected peripherals\n"
        "                          bypass. (env: DITING_BLE_PRESENCE_GATE)\n"
        "  DITING_LAN_PROBE=0|1    override scene's LAN active-probe default.\n"
        "                          1 forces NBNS / SSDP / mDNS-meta probes on;\n"
        "                          0 forces them off. Scene defaults: home /\n"
        "                          office / audit on, public off. Public-scene\n"
        "                          one-shot consent (uppercase P in LAN view)\n"
        "                          ignores this var. Env-only.\n"
        "  DITING_LAN_UPNP_FETCH=0|1\n"
        "                          gate the optional HTTP fetch of UPnP LOCATION\n"
        "                          URLs (for friendlyName / modelName). Default\n"
        "                          1; M-SEARCH still runs when 0. Env-only.\n"
        "  --version, -V           print the running version and exit\n"
        "  -h, --help              show this message\n"
    )


# ---------- agent-facing command surface (single source of truth) ----------
#
# This declarative table backs BOTH the per-subcommand `--help` text and
# the `capabilities` manifest, so the two can never drift. Each flag's
# `type` is one of bool / duration / seconds / string / path; `output`
# is one of json-object / json-lines / text. Keep entries data-only —
# no behaviour lives here, just description.

CAPABILITIES_SCHEMA_VERSION = 1

# Deprecated verb → canonical verb. Forwarded with a one-line stderr
# notice, and advertised in the manifest's `deprecated_aliases`.
_DEPRECATED_ALIASES = {
    "once": "status",
    "watch": "stream",
    "monitor": "stream",
}
# Spelling alias — forwarded silently, not advertised in the manifest.
_SILENT_ALIASES = {"analyse": "analyze"}

_COMMANDS: list[dict] = [
    {
        "name": "status",
        "summary": "print the current connection + permission snapshot and exit",
        "output": "json-object",
        "flags": [
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit one JSON object (backend, permission_state, associated, connection)"},
        ],
        "exit_codes": {"0": "associated", "1": "not associated", "2": "usage error"},
        "examples": ["diting status", "diting status --json | jq .connection.rssi_dbm"],
    },
    {
        "name": "scan",
        "summary": "one-shot sensor snapshot (Wi-Fi and/or BLE) and exit",
        "output": "json-object",
        "flags": [
            {"name": "--wifi", "type": "bool", "default": False, "repeatable": False,
             "help": "include the Wi-Fi scan list (default: both sensors)"},
            {"name": "--ble", "type": "bool", "default": False, "repeatable": False,
             "help": "include the BLE advertisement list (default: wifi+ble)"},
            {"name": "--lan", "type": "bool", "default": False, "repeatable": False,
             "help": "include a LAN host snapshot"},
            {"name": "--mdns", "type": "bool", "default": False, "repeatable": False,
             "help": "include an mDNS/Bonjour service snapshot"},
            {"name": "--duration", "type": "duration", "default": "4s", "repeatable": False,
             "help": "collection window for streaming sensors (Ns/Nm/Nh or bare seconds)"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit one JSON object keyed by sensor (wifi, ble, lan, mdns)"},
        ],
        "exit_codes": {"0": "at least one sensor returned data",
                       "1": "no sensor returned data", "2": "usage error"},
        "examples": ["diting scan --json",
                     "diting scan --wifi --json | jq '.wifi | length'"],
    },
    {
        "name": "stream",
        "summary": "headless canonical-JSONL event stream (long-runs / pipelines)",
        "output": "json-lines",
        "flags": [
            {"name": "--sensors", "type": "string", "default": "wifi,latency,rf", "repeatable": False,
             "help": "comma list from wifi,latency,rf,ble,lan,mdns (or all); default wifi,latency,rf"},
            {"name": "--duration", "type": "duration", "default": None, "repeatable": False,
             "help": "bound the run (Ns/Nm/Nh or bare seconds); unbounded until Ctrl+C when omitted"},
            {"name": "--out", "type": "path", "default": None, "repeatable": False,
             "help": "write JSONL to FILE instead of stdout"},
            {"name": "--notify", "type": "bool", "default": False, "repeatable": False,
             "help": "raise macOS notifications on anomaly events"},
            {"name": "--gateway", "type": "string", "default": None, "repeatable": False,
             "help": "override the gateway IP for latency probing"},
            {"name": "--wan", "type": "string", "default": None, "repeatable": False,
             "help": "override the WAN target for latency probing"},
        ],
        "exit_codes": {"0": "clean exit", "2": "usage error"},
        "examples": ["diting stream | jq 'select(.type==\"roam\")'",
                     "diting stream --duration 5m --out /tmp/cap.jsonl"],
    },
    {
        "name": "calibrate",
        "summary": "record an empty-room RSSI baseline (default 300 s)",
        "output": "text",
        "flags": [
            {"name": "--duration", "type": "seconds", "default": "300", "repeatable": False,
             "help": "sampling window in seconds (minimum 10)"},
        ],
        "exit_codes": {"0": "baseline saved", "2": "usage error", "130": "cancelled (Ctrl+C)"},
        "examples": ["diting calibrate --duration 120"],
    },
    {
        "name": "analyze",
        "summary": "read a JSONL log and print rule-based insights",
        "output": "json-object",
        "flags": [
            {"name": "--since", "type": "duration", "default": None, "repeatable": False,
             "help": "keep only events within the last DUR (7d/24h/90m)"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit the full report as one JSON object to stdout"},
            {"name": "--for-llm", "type": "bool", "default": False, "repeatable": False,
             "help": "write ONE .md briefing (prompt + report) and copy it to the clipboard"},
            {"name": "--out-dir", "type": "path", "default": None, "repeatable": False,
             "help": "(-o) output .md file or directory for --for-llm; implies --for-llm"},
            {"name": "--anonymize", "type": "bool", "default": False, "repeatable": False,
             "help": "replace identifiers with stable handles in the briefing"},
            {"name": "--raw", "type": "bool", "default": False, "repeatable": False,
             "help": "also hand the AI the raw event log (implies --for-llm)"},
        ],
        "exit_codes": {"0": "report produced", "2": "usage error"},
        "examples": ["diting analyze",
                     "diting analyze diting-20260608.jsonl --json | jq .insights",
                     "diting analyze *.jsonl --since 7d --for-llm"],
    },
    {
        "name": "replay",
        "summary": "replay a recorded JSONL event log chronologically",
        "output": "json-lines",
        "flags": [
            {"name": "--speed", "type": "string", "default": "0", "repeatable": False,
             "help": "playback multiplier (> 0; 0 or --no-delay replays immediately)"},
            {"name": "--type", "type": "string", "default": None, "repeatable": False,
             "help": "comma-separated event types to include (e.g. roam,loss_burst)"},
            {"name": "--limit", "type": "string", "default": None, "repeatable": False,
             "help": "stop after N matching events"},
            {"name": "--no-delay", "type": "bool", "default": False, "repeatable": False,
             "help": "print events immediately without sleeping between timestamps"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit sorted/filtered canonical JSONL lines to stdout"},
        ],
        "exit_codes": {"0": "replay completed", "2": "usage error"},
        "examples": ["diting replay diting-20260608.jsonl --type roam,loss_burst",
                     "diting replay diting-20260608.jsonl --limit 20 --json"],
    },
    {
        "name": "troubleshoot",
        "summary": "run scenario-guided Wi-Fi diagnostics (zoom / slow / roam)",
        "output": "json-object",
        "flags": [
            {"name": "--log", "type": "path", "default": None, "repeatable": False,
             "help": "diagnose offline from a saved JSONL capture instead of live link"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured {scenario,source,verdict,checks,recommendations} JSON"},
        ],
        "exit_codes": {"0": "diagnosis produced", "2": "usage error"},
        "examples": ["diting troubleshoot zoom --log diting-20260608.jsonl --json",
                     "diting troubleshoot slow"],
    },
    {
        "name": "checkup",
        "summary": "run an explicit room privacy, BLE tracker, and gateway security checkup",
        "output": "json-object",
        "flags": [
            {"name": "--no-ports", "type": "bool", "default": False, "repeatable": False,
             "help": "skip bounded camera TCP port & RTSP/HTTP banner checks"},
            {"name": "--no-wifi", "type": "bool", "default": False, "repeatable": False,
             "help": "skip nearby Wi-Fi spy-camera AP scan"},
            {"name": "--no-ble", "type": "bool", "default": False, "repeatable": False,
             "help": "skip nearby BLE personal tracker & spy-camera beacon scan"},
            {"name": "--no-gateway", "type": "bool", "default": False, "repeatable": False,
             "help": "skip router UPnP IGD, NAT-PMP, risky port, and DNS hijack audit"},
            {"name": "--duration", "type": "duration", "default": "20s", "repeatable": False,
             "help": "LAN sweep timeout (Ns/Nm or bare seconds)"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured {verdict,lan_findings,wifi_findings,ble_findings,gateway_audit,onvif_devices,limitations} JSON"},
        ],
        "exit_codes": {"0": "checkup completed", "1": "all sensors unavailable", "2": "usage error"},
        "examples": ["diting checkup",
                     "diting checkup --json | jq .verdict",
                     "diting checkup --no-ports --no-wifi --no-ble --json"],
    },
    {
        "name": "outages",
        "summary": "show recorded Wi-Fi, gateway, and WAN outage history",
        "output": "json-object",
        "flags": [
            {"name": "--days", "type": "string", "default": "7", "repeatable": False,
             "help": "trailing window in days to include (default 7)"},
            {"name": "--raw", "type": "bool", "default": False, "repeatable": False,
             "help": "include isolated sub-minute router ICMP echo artifacts without WAN drop"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured {days,count,total_downtime_s,uptime_pct,outages} JSON"},
        ],
        "exit_codes": {"0": "ok", "2": "usage error"},
        "examples": ["diting outages", "diting outages --days 30 --json"],
    },
    {
        "name": "history",
        "summary": "browse unified historical outages and network, device, and security activity",
        "output": "json-object",
        "flags": [
            {"name": "--since", "type": "duration", "default": "7d", "repeatable": False,
             "help": "trailing window (e.g. 24h, 7d, 30d; default 7d)"},
            {"name": "--category", "type": "string", "default": "all", "repeatable": False,
             "help": "filter by category: all, outages, network, devices, or security"},
            {"name": "--search", "type": "string", "default": None, "repeatable": False,
             "help": "case-insensitive substring filter across title, summary, SSID, IP, and MAC"},
            {"name": "--limit", "type": "string", "default": "100", "repeatable": False,
             "help": "maximum entries to return (1..500, default 100)"},
            {"name": "--raw", "type": "bool", "default": False, "repeatable": False,
             "help": "include isolated sub-minute router ICMP artifacts"},
            {"name": "--verbose", "type": "bool", "default": False, "repeatable": False,
             "help": "include single-sample latency spikes, RF motion, and routine reconnects"},
            {"name": "--markdown", "type": "bool", "default": False, "repeatable": False,
             "help": "render localized Markdown timeline for clipboard or notes"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured {since_s,category,counts,entries} JSON"},
        ],
        "exit_codes": {"0": "ok", "2": "usage error"},
        "examples": [
            "diting history",
            "diting history --since 24h --category outages --json",
            "diting history --since 7d --search 192.168 --markdown",
        ],
    },
    {
        "name": "devices",
        "summary": "review online/7d LAN & BLE devices and confirm, flag, or baseline trust state",
        "output": "json-object",
        "flags": [
            {"name": "--unconfirmed", "type": "bool", "default": False, "repeatable": False,
             "help": "list: show only unconfirmed and suspicious non-gateway/non-self devices"},
            {"name": "--suspicious", "type": "bool", "default": False, "repeatable": False,
             "help": "list: show only devices flagged suspicious"},
            {"name": "--active", "type": "bool", "default": False, "repeatable": False,
             "help": "list: show only devices currently online on the active LAN"},
            {"name": "--days", "type": "string", "default": "7", "repeatable": False,
             "help": "trailing window in days to inspect (default 7)"},
            {"name": "--alias", "type": "string", "default": None, "repeatable": False,
             "help": "trust / flag: set or update a human-readable device alias"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured JSON for list / trust / flag / reset / trust-active"},
        ],
        "exit_codes": {"0": "ok", "2": "usage error"},
        "examples": [
            "diting devices --unconfirmed",
            "diting devices trust aa:bb:cc:dd:ee:ff --alias \"Living Room TV\"",
            "diting devices flag 192.168.1.77 --json",
            "diting devices trust-active --json",
        ],
    },
    {
        "name": "notify",
        "summary": "inspect or adjust notification mode, pause/snooze, quiet hours, cooldown, and channels",
        "output": "json-object",
        "flags": [
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured JSON notification preferences"},
        ],
        "exit_codes": {"0": "ok", "2": "usage error"},
        "examples": [
            "diting notify",
            "diting notify mode threats_only",
            "diting notify snooze 1h --json",
            "diting notify category rf off",
        ],
    },
    {
        "name": "report",
        "summary": "summarize 7-day network stability, fault attribution, jitter windows, and newcomer dwell",
        "output": "json-object",
        "flags": [
            {"name": "--days", "type": "string", "default": "7", "repeatable": False,
             "help": "trailing window in days to summarize (default 7)"},
            {"name": "--markdown", "type": "bool", "default": False, "repeatable": False,
             "help": "render a Markdown weekly digest for notes or clipboard"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured {days,score,grade,uptime_pct,attribution,daily_buckets,peak_issue_window,devices} JSON"},
        ],
        "exit_codes": {"0": "ok", "2": "usage error"},
        "examples": ["diting report", "diting report --markdown", "diting report --days 7 --json"],
    },
    {
        "name": "companion",
        "summary": "manage diting-mobile pairing (pair / status / unpair / camera)",
        "output": "json-object",
        "flags": [
            {"name": "--relay", "type": "string", "default": None, "repeatable": False,
             "help": "relay URL for `companion pair` (env: DITING_COMPANION_RELAY)"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured JSON for `companion pair / status / unpair / camera`"},
        ],
        "exit_codes": {"0": "ok", "1": "runtime / relay / helper error", "2": "unknown action"},
        "examples": ["diting companion pair", "diting companion pair --json", "diting companion status --json"],
    },
    {
        "name": "daemon",
        "summary": "manage the 24x7 background sentinel (status / start / stop / restart / install / uninstall / logs / run)",
        "output": "json-object",
        "flags": [
            {"name": "-n", "type": "string", "default": "50", "repeatable": False,
             "help": "logs: number of trailing log lines"},
            {"name": "--duration", "type": "duration", "default": None, "repeatable": False,
             "help": "run: optional bounded duration in seconds (e.g. 10s)"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit structured JSON output"},
        ],
        "exit_codes": {"0": "ok", "1": "runtime error", "2": "usage error"},
        "examples": [
            "diting daemon status --json",
            "diting daemon install",
            "diting daemon start",
            "diting daemon stop",
        ],
    },
    {
        "name": "capture",
        "summary": "manage detached capture sessions (start / list / status / stop / tail)",
        "output": "json-object",
        "flags": [
            {"name": "--name", "type": "string", "default": None, "repeatable": False,
             "help": "session name (start / status / stop / tail)"},
            {"name": "--sensors", "type": "string", "default": None, "repeatable": False,
             "help": "sensors for the spawned stream (see `stream --sensors`)"},
            {"name": "--out", "type": "path", "default": None, "repeatable": False,
             "help": "capture file for start (default under the state dir)"},
            {"name": "--duration", "type": "duration", "default": None, "repeatable": False,
             "help": "bounded run for start (Ns/Nm/Nh)"},
            {"name": "--all", "type": "bool", "default": False, "repeatable": False,
             "help": "stop: stop every running session"},
            {"name": "-n", "type": "string", "default": "20", "repeatable": False,
             "help": "tail: number of lines"},
            {"name": "-f", "type": "bool", "default": False, "repeatable": False,
             "help": "tail: follow the capture"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "machine-readable output for list / status / start"},
        ],
        "exit_codes": {"0": "ok", "1": "unknown session", "2": "usage error"},
        "examples": [
            "diting capture start --name nightwatch --sensors all",
            "diting capture list --json",
            "diting capture tail --name nightwatch -n 50 -f",
            "diting capture stop --name nightwatch",
        ],
    },
    {
        "name": "setup",
        "summary": "drive + verify the macOS TCC grants the helper needs",
        "output": "json-object",
        "flags": [
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "probe once and emit a per-permission JSON state (non-blocking)"},
        ],
        "exit_codes": {"0": "required grants present", "1": "a required grant missing",
                       "2": "usage error"},
        "examples": ["diting setup", "diting setup --json | jq .ready"],
    },
    {
        "name": "update",
        "summary": "check for and install the latest diting release",
        "output": "json-object",
        "flags": [
            {"name": "--check", "type": "bool", "default": False, "repeatable": False,
             "help": "report whether an update is available; do not install"},
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit {current,latest,update_available} as JSON (no install)"},
        ],
        "exit_codes": {"0": "up to date / reported / installed ok",
                       "1": "could not check for updates, or the installer failed"},
        "examples": ["diting update --check",
                     "diting update --json | jq .update_available",
                     "diting update"],
    },
    {
        "name": "capabilities",
        "summary": "emit a machine-readable manifest of the CLI surface",
        "output": "json-object",
        "flags": [
            {"name": "--json", "type": "bool", "default": False, "repeatable": False,
             "help": "emit the manifest as one JSON object (else pretty-print)"},
        ],
        "exit_codes": {"0": "ok"},
        "examples": ["diting capabilities --json | jq '.commands[].name'"],
    },
]

# Canonical verb names, in declared order.
_CANONICAL_VERBS = [c["name"] for c in _COMMANDS]


def _resolve_alias(cmd: str) -> str:
    """Map a subcommand token to its canonical verb. Deprecation and
    spelling aliases resolve; canonical / unknown tokens pass through."""
    return _DEPRECATED_ALIASES.get(cmd, _SILENT_ALIASES.get(cmd, cmd))


def _command(name: str) -> dict:
    for c in _COMMANDS:
        if c["name"] == name:
            return c
    raise KeyError(name)


def _parse_duration_seconds(raw: str) -> float:
    """Shared `--duration` / `--since` grammar: a bare `<int>` (seconds),
    or `<int>` suffixed with `s`/`m`/`h` (and `d`, inherited from the
    analyze grammar). Raises ValueError on anything else."""
    s = raw.strip()
    if s.isdigit():
        return float(int(s))
    from .. import analyze
    return analyze.parse_since(s).total_seconds()


def _flag_usage(flag: dict) -> str:
    if flag["type"] == "bool":
        return f"[{flag['name']}]"
    placeholder = {
        "duration": "D", "seconds": "SECS", "path": "PATH",
    }.get(flag["type"], "VALUE")
    return f"[{flag['name']} {placeholder}]"


def _render_help(name: str) -> str:
    """Build a subcommand's `--help` text from its descriptor so help and
    the `capabilities` manifest stay in lock-step."""
    desc = _command(name)
    positional = (
        " [PATH ...]" if name in ("analyze", "replay")
        else (" <zoom|slow|roam>" if name == "troubleshoot"
              else (" [list|trust|flag|reset|trust-active] [ID]" if name == "devices"
                    else (" [status|mode|snooze|resume|desktop|mobile|cooldown|category|quiet-hours]" if name == "notify" else "")))
    )
    usage_flags = " ".join(_flag_usage(f) for f in desc["flags"])
    lines = [
        f"usage: diting {name}{positional}"
        + (f" {usage_flags}" if usage_flags else ""),
        "",
        desc["summary"] + ".",
    ]
    if desc["flags"]:
        lines.append("")
        width = max(len(f["name"]) for f in desc["flags"])
        for f in desc["flags"]:
            lines.append(f"  {f['name']:<{width}}  {f['help']}")
    if desc.get("examples"):
        lines.append("")
        lines.append("Examples:")
        lines.extend(f"  {ex}" for ex in desc["examples"])
    lines.append("")
    lines.append("Exit codes: " + " · ".join(
        f"{k} {v}" for k, v in desc["exit_codes"].items()
    ))
    return "\n".join(lines) + "\n"


def _capabilities_manifest() -> dict:
    """The self-describing surface manifest. Built from `_COMMANDS` so it
    can never drift from actual parsing / help."""
    return {
        "schema_version": CAPABILITIES_SCHEMA_VERSION,
        "exit_code_convention": {
            "0": "success",
            "1": "runtime error",
            "2": "usage error",
        },
        "deprecated_aliases": dict(_DEPRECATED_ALIASES),
        "commands": [
            {
                "name": c["name"],
                "summary": c["summary"],
                "output": c["output"],
                "exit_codes": c["exit_codes"],
                "flags": [
                    {
                        "name": f["name"],
                        "type": f["type"],
                        "default": f["default"],
                        "repeatable": f["repeatable"],
                    }
                    for f in c["flags"]
                ],
            }
            for c in _COMMANDS
        ],
    }


# Every dispatchable subcommand token: canonical verbs + deprecation
# aliases + the spelling alias. Used to detect "is the next argv token a
# subcommand or a --log path" and to gate the default-TUI flag extraction.
_KNOWN_SUBCOMMANDS = (
    set(_CANONICAL_VERBS) | set(_DEPRECATED_ALIASES) | set(_SILENT_ALIASES)
)

