"""Sensor CLI commands: ``status``, ``scan``, ``stream``, ``calibrate``."""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from collections import defaultdict

from ..environment import write_calibration
from ..event_log import EventLogger
from ..i18n import t
from ..models import Connection
from ..network import NetworkInventory, format_bssid, load_inventory
from ..poller import ConnectionUpdate, ScanUpdate, WiFiPoller
from . import _backend
from .args import _scan_interval
from .registry import (
    _denied_hint,
    _emit_cli_error,
    _fallback_hint,
    _fmt,
    _parse_duration_seconds,
    _pop_arg_value,
    _render_help,
)

# ---------- one-shot mode ----------

def _print_connection(c: Connection, inv: NetworkInventory) -> None:
    # Acronyms that mean the same thing in both languages keep their
    # English form (SSID / BSSID / RSSI / MCS / NSS / IP / Tx Rate /
    # Max Link / PHY Mode); only the descriptive labels translate.
    rows: list[tuple[str, str]] = [
        ("SSID", _fmt(c.ssid)),
        ("BSSID", format_bssid(c.bssid, c.channel, inv)),
        ("RSSI", _fmt(c.rssi_dbm, " dBm")),
        (t("Noise"), _fmt(c.noise_dbm, " dBm")),
        ("Tx Rate", _fmt(c.tx_rate_mbps, " Mbps")),
    ]
    # Hide contradictory Max Link when CoreWLAN reports stale Max < Tx
    # (mirrors ConnectionPanel's `_tx_max_row_value`; --json stays untouched).
    if not (
        c.tx_rate_mbps is not None
        and c.max_link_speed_mbps is not None
        and c.tx_rate_mbps > c.max_link_speed_mbps
    ):
        rows.append(("Max Link", _fmt(c.max_link_speed_mbps, " Mbps")))
    rows.extend([
        (t("Channel"), _fmt(c.channel)),
        (t("Width"), _fmt(c.channel_width_mhz, " MHz")),
        (t("Band"), _fmt(c.channel_band)),
        ("PHY Mode", _fmt(c.phy_mode)),
        (t("Security"), _fmt(c.security)),
        ("MCS", _fmt(c.mcs_index)),
        ("NSS", _fmt(c.nss)),
        (t("Country"), _fmt(c.country_code)),
        (t("This Mac"), _fmt(c.interface_mac)),
        ("IP", _fmt(c.ip_address)),
        (t("Router"), _fmt(c.router_ip)),
    ])
    # cell-aware width so a Chinese label like "本机 MAC" (8 cells)
    # lines up with an ASCII label like "Tx Rate" (7 cells) in the
    # same column instead of the byte-counting str.ljust default.
    from ..i18n import pad_cells
    from rich.cells import cell_len
    label_w = max(cell_len(label) for label, _ in rows)
    for label, value in rows:
        print(f"  {pad_cells(label, label_w)}  {value}")


def _run_status(args: list[str] | None = None) -> None:
    rest = list(args or [])
    if "--help" in rest or "-h" in rest:
        print(_render_help("status"), end="")
        return
    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    if rest:
        _emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="status", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    backend = _backend.get_wifi_backend()()
    conn = backend.get_connection()
    state = backend.permission_state()
    if json_mode:
        from ..models import connection_to_dict
        payload = {
            "backend": backend.name,
            "permission_state": state,
            "associated": conn is not None,
            "connection": connection_to_dict(conn) if conn else None,
        }
        print(json.dumps(payload, ensure_ascii=False))
        sys.exit(0 if conn is not None else 1)
    inv = load_inventory()
    print(t("backend:    {name}", name=backend.name))
    if conn is None:
        print(t("status:     not associated"))
        sys.exit(1)
    print(t("timestamp:  {ts}", ts=conn.timestamp.isoformat(timespec="seconds")))
    print()
    _print_connection(conn, inv)
    if state == "denied":
        print()
        print(_denied_hint(), end="")
    elif state == "fallback":
        print()
        print(_fallback_hint(), end="")


# ---------- scan (one-shot sensor snapshot) ----------

def _scan_result_to_dict(r) -> dict:
    """Serialize a `ScanResult` to a JSON-safe dict (datetime → ISO)."""
    from dataclasses import asdict
    d = asdict(r)
    ts = d.get("timestamp")
    if hasattr(ts, "isoformat"):
        d["timestamp"] = ts.isoformat()
    return d


def _scan_wifi() -> list[dict]:
    """One-shot Wi-Fi scan via the Swift helper. Raises on hard failure
    (no helper, timeout, non-zero exit, malformed JSON) so the caller can
    shape a per-sensor structured error."""
    from .. import _helper
    binary = _helper.find_helper()
    if binary is None:
        raise RuntimeError(
            "diting-tianer helper not found; cannot scan Wi-Fi"
        )
    results, _iface, err = _helper.scan_with_error(binary)
    if err is not None:
        raise RuntimeError(err)
    return [_scan_result_to_dict(r) for r in results]


def _ble_device_to_dict(d, decode_all) -> dict:
    """JSON-safe view of a `BLEDevice` plus any decoded payload fields."""
    out: dict = {
        "identifier": d.identifier,
        "name": d.name,
        "vendor": d.vendor,
        "vendor_id": d.vendor_id,
        "rssi_dbm": d.rssi_dbm,
        "services": list(d.services),
        "type": d.type,
        "device_class": d.device_class,
        "is_connected": d.is_connected,
        "first_seen": d.first_seen.isoformat() if d.first_seen else None,
        "last_seen": d.last_seen.isoformat() if d.last_seen else None,
    }
    try:
        decoded = decode_all(d)
    except Exception:
        decoded = None
    if decoded:
        out["decoded"] = decoded
    return out


async def _scan_ble(duration_s: float) -> list[dict]:
    """Collect BLE adverts for ``duration_s`` via the helper's ble-scan,
    then decode. Raises when the sensor is unreachable so the caller can
    shape a per-sensor structured error."""
    from .. import _helper
    from ..ble import BLEPoller
    from ..decoders import decode_all
    binary = _helper.find_helper()
    if binary is None:
        raise RuntimeError(
            "diting-tianer helper not found; cannot scan BLE"
        )
    poller = BLEPoller(binary, presence_gate_s=0.0)
    latest: dict = {"devices": [], "perm": "unknown"}

    async def consume() -> None:
        async for update in poller.events():
            latest["perm"] = update.permission_state
            latest["devices"] = list(update.devices) + list(update.connected)

    task = asyncio.create_task(consume(), name="scan-ble")
    try:
        await asyncio.wait_for(task, timeout=max(0.5, duration_s))
    except asyncio.TimeoutError:
        pass  # task is cancelled by wait_for; we keep what we collected
    finally:
        if not task.done():
            task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
        try:
            poller.stop()
        except Exception:  # noqa: BLE001
            pass
    perm = latest["perm"]
    if perm == "unknown":
        perm = getattr(poller, "permission_state", "unknown")
    if not latest["devices"]:
        if perm == "denied":
            raise RuntimeError(
                "BLE unavailable (permission: denied) — run `diting setup` or grant "
                "Bluetooth access to diting-tianer.app in System Settings → Privacy & Security → Bluetooth"
            )
        if perm == "incompatible":
            raise RuntimeError(
                "BLE unavailable (helper incompatible: missing ble-scan) — "
                "rebuild with `make helper` or reinstall diting"
            )
        if perm == "unavailable":
            raise RuntimeError(
                "BLE unavailable (permission: unavailable) — "
                "reinstall diting-tianer.app or run `diting setup`"
            )
        if perm == "error":
            raise RuntimeError(
                "BLE scan failed (Bluetooth may be powered off or helper exited with error)"
            )
        if perm == "unknown":
            auth = await asyncio.to_thread(
                _helper.bluetooth_authorization_status, binary,
            )
            if auth in ("denied", "restricted", "not_determined"):
                raise RuntimeError(
                    f"BLE unavailable (Bluetooth permission: {auth}) — "
                    "run `diting setup` to grant Bluetooth access to diting-tianer.app"
                )
    return [_ble_device_to_dict(d, decode_all) for d in latest["devices"]]


def _dataclass_snapshot_to_dict(obj) -> dict:
    """JSON-safe dict for a frozen snapshot dataclass (LANHost /
    BonjourDevice): `asdict` + top-level datetime → ISO-8601."""
    from dataclasses import asdict
    d = asdict(obj)
    for k, v in list(d.items()):
        if hasattr(v, "isoformat"):
            d[k] = v.isoformat()
    return d


async def _collect_latest(poller, attr: str, duration_s: float, *, name: str):
    """Drive ``poller.events()`` for ``duration_s`` and return the latest
    snapshot's ``attr`` list. Stops the poller afterwards."""
    latest: dict = {"items": []}

    async def consume() -> None:
        async for update in poller.events():
            latest["items"] = list(getattr(update, attr))

    task = asyncio.create_task(consume(), name=name)
    try:
        await asyncio.wait_for(task, timeout=max(0.5, duration_s))
    except asyncio.TimeoutError:
        pass
    finally:
        if not task.done():
            task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):
            pass
        try:
            poller.stop()
        except Exception:  # noqa: BLE001
            pass
    return latest["items"]


async def _scan_lan(duration_s: float) -> list[dict]:
    """One-shot LAN host snapshot. Raises when the host is not associated
    (no subnet to enumerate)."""
    from ..lan import LANInventoryPoller
    try:
        conn = _backend.get_wifi_backend()().get_connection()
    except Exception:
        conn = None
    if conn is None or not conn.router_ip:
        raise RuntimeError("not associated; cannot enumerate the LAN")
    poller = LANInventoryPoller(connection_provider=lambda: conn)
    hosts = await _collect_latest(poller, "hosts", duration_s, name="scan-lan")
    return [_dataclass_snapshot_to_dict(h) for h in hosts]


async def _scan_mdns(duration_s: float) -> list[dict]:
    """One-shot mDNS/Bonjour service snapshot."""
    from ..mdns import BonjourPoller
    poller = BonjourPoller()
    devices = await _collect_latest(poller, "devices", duration_s, name="scan-mdns")
    return [_dataclass_snapshot_to_dict(d) for d in devices]


async def _run_scan(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("scan"), end="")
        return
    json_mode = "--json" in rest
    want_wifi = "--wifi" in rest
    want_ble = "--ble" in rest
    want_lan = "--lan" in rest
    want_mdns = "--mdns" in rest
    rest = [
        a for a in rest
        if a not in ("--json", "--wifi", "--ble", "--lan", "--mdns")
    ]
    if not any((want_wifi, want_ble, want_lan, want_mdns)):
        # Default to the always-available pair; LAN/mDNS are opt-in (slower,
        # and LAN may active-probe).
        want_wifi = want_ble = True
    duration_s = 4.0
    dur_present, raw = _pop_arg_value(rest, "--duration")
    if dur_present:
        if raw is None or not raw.strip():
            _emit_cli_error(
                t("diting {cmd}: {flag} requires a value", cmd="scan", flag="--duration"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            duration_s = _parse_duration_seconds(raw)
        except ValueError as exc:
            _emit_cli_error(
                t("diting scan: invalid --duration value: {exc}", exc=str(exc)),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        if duration_s <= 0:
            _emit_cli_error(
                t("diting scan: invalid --duration value: {exc}", exc="must be positive"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
    if rest:
        _emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="scan", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    result: dict = {}
    any_ok = False
    if want_wifi:
        try:
            result["wifi"] = _scan_wifi()
            any_ok = True
        except Exception as exc:  # noqa: BLE001 — per-sensor structured error
            result["wifi"] = {"error": str(exc), "code": 1}
    if want_ble:
        try:
            result["ble"] = await _scan_ble(duration_s)
            any_ok = True
        except Exception as exc:  # noqa: BLE001 — per-sensor structured error
            result["ble"] = {"error": str(exc), "code": 1}
    if want_lan:
        try:
            result["lan"] = await _scan_lan(duration_s)
            any_ok = True
        except Exception as exc:  # noqa: BLE001 — per-sensor structured error
            result["lan"] = {"error": str(exc), "code": 1}
    if want_mdns:
        try:
            result["mdns"] = await _scan_mdns(duration_s)
            any_ok = True
        except Exception as exc:  # noqa: BLE001 — per-sensor structured error
            result["mdns"] = {"error": str(exc), "code": 1}

    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
    else:
        _print_scan_human(result, chrome=sys.stdout)
    sys.exit(0 if any_ok else 1)


def _format_scan_row(sensor: str, row: dict) -> str:
    """Format one human-readable row for `diting scan`."""
    if sensor == "wifi":
        ssid = row.get("ssid") or t("(hidden)")
        rssi = _fmt(row.get("rssi_dbm"), " dBm")
        parts = [f"  {ssid}", rssi]
        ch = row.get("channel")
        band = row.get("channel_band")
        if ch is not None:
            parts.append(f"ch {ch}" + (f" ({band})" if band else ""))
        elif band:
            parts.append(str(band))
        return "  ".join(parts)
    if sensor == "ble":
        name = row.get("name")
        vendor = row.get("vendor")
        dtype = row.get("type")
        decoded = row.get("decoded") if isinstance(row.get("decoded"), dict) else {}
        dclass = decoded.get("nearby_info.device_class") or decoded.get("ms_cdp.device_type_name")
        short_id = str(row.get("identifier") or "")[:8]
        detail = name or dtype or dclass
        if vendor and detail and detail.lower() != vendor.lower():
            label = f"{vendor} · {detail}"
        elif detail:
            label = str(detail)
        elif vendor:
            label = str(vendor)
        else:
            label = short_id or "?"
        if row.get("is_connected"):
            suffix = f"  [{t('connected')}]"
        else:
            suffix = f"  {_fmt(row.get('rssi_dbm'), ' dBm')}"
        return f"  {label}{suffix}"
    if sensor == "lan":
        ip = row.get("ip") or "?"
        if row.get("is_self"):
            name = t("this Mac")
        elif row.get("is_gateway"):
            name = t("gateway")
        else:
            name = (
                row.get("bonjour_name")
                or row.get("upnp_friendly_name")
                or row.get("nbns_name")
                or row.get("hostname")
            )
        dclass = row.get("device_class")
        vendor = row.get("vendor")
        mac = row.get("mac")
        parts = [f"  {ip}"]
        if name:
            parts.append(str(name))
        if dclass:
            parts.append(f"[{t(str(dclass))}]")
        if vendor:
            parts.append(str(vendor))
        elif row.get("is_randomised_mac"):
            parts.append(t("(random MAC)"))
        if mac and mac != "—":
            parts.append(str(mac))
        return "  ".join(parts)
    label = (
        row.get("ssid") or row.get("name")
        or row.get("hostname") or row.get("ip")
        or row.get("identifier") or "?"
    )
    rssi = row.get("rssi_dbm")
    suffix = f"  {_fmt(rssi, ' dBm')}" if "rssi_dbm" in row else ""
    return f"  {label}{suffix}"


_RE_SCAN_BLE_AUTH = re.compile(
    r"^BLE unavailable \(Bluetooth permission: (denied|restricted|not_determined)\)"
    r" — run `diting setup` to grant Bluetooth access to diting-tianer\.app$"
)


def _localize_scan_error(msg: str) -> str:
    """Translate structured sensor error strings for human ``diting scan``
    output while keeping ``--json`` payloads stable English."""
    translated = t(msg)
    if translated != msg:
        return translated
    m = _RE_SCAN_BLE_AUTH.match(msg)
    if m:
        return t(
            "BLE unavailable (Bluetooth permission: {state}) — "
            "run `diting setup` to grant Bluetooth access to diting-tianer.app",
            state=t(m.group(1)),
        )
    return msg


def _print_scan_human(result: dict, *, chrome) -> None:
    for sensor in ("wifi", "ble", "lan", "mdns"):
        if sensor not in result:
            continue
        val = result[sensor]
        print(f"== {sensor} ==", file=chrome)
        if isinstance(val, dict) and "error" in val:
            print(
                t("  error: {msg}", msg=_localize_scan_error(str(val["error"]))),
                file=chrome,
            )
            continue
        rows = list(val)
        if sensor == "wifi":
            rows.sort(
                key=lambda r: (
                    r.get("rssi_dbm") is None,
                    -(r.get("rssi_dbm") if r.get("rssi_dbm") is not None else -999),
                    (r.get("ssid") or "").lower(),
                )
            )
        elif sensor == "ble":
            rows.sort(
                key=lambda r: (
                    not bool(r.get("is_connected")),
                    r.get("rssi_dbm") is None,
                    -(r.get("rssi_dbm") if r.get("rssi_dbm") is not None else -999),
                    (r.get("name") or r.get("vendor") or "").lower(),
                )
            )
        print(t("  {n} result(s)", n=len(rows)), file=chrome)
        for row in rows:
            print(_format_scan_row(sensor, row), file=chrome)



# ---------- stream (headless JSONL) ----------

def _parse_stream_args(
    args: list[str],
    *,
    notify_default: bool = False,
) -> dict | None:
    """Validate ``diting stream`` flags up front before scene/sensor startup.

    Returns ``None`` after printing help on ``-h``/``--help``, exits 2 on usage
    errors, or returns a parsed option dict for ``_run_stream()``.
    """
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("stream"), end="")
        return None
    notify = notify_default or ("--notify" in rest)
    rest = [a for a in rest if a != "--notify"]
    out_present, out_path = _pop_arg_value(rest, "--out")
    if out_present and not out_path:
        print(t("diting {cmd}: {flag} requires a value", cmd="stream", flag="--out"), file=sys.stderr)
        sys.exit(2)
    gw_present, gateway_override = _pop_arg_value(rest, "--gateway")
    if gw_present and not gateway_override:
        print(t("diting {cmd}: {flag} requires a value", cmd="stream", flag="--gateway"), file=sys.stderr)
        sys.exit(2)
    wan_present, wan_override = _pop_arg_value(rest, "--wan")
    if wan_present and not wan_override:
        print(t("diting {cmd}: {flag} requires a value", cmd="stream", flag="--wan"), file=sys.stderr)
        sys.exit(2)
    duration_s: float | None = None
    dur_present, raw = _pop_arg_value(rest, "--duration")
    if dur_present:
        if raw is None or not raw.strip():
            print(t("diting {cmd}: {flag} requires a value", cmd="stream", flag="--duration"), file=sys.stderr)
            sys.exit(2)
        try:
            duration_s = _parse_duration_seconds(raw)
        except ValueError as exc:
            print(t("diting stream: invalid --duration value: {exc}", exc=str(exc)),
                  file=sys.stderr)
            sys.exit(2)
        if duration_s <= 0:
            print(t("diting stream: invalid --duration value: {exc}", exc="must be positive"),
                  file=sys.stderr)
            sys.exit(2)

    sensors_present, sensors_raw = _pop_arg_value(rest, "--sensors")
    if sensors_present and not sensors_raw:
        print(t("diting {cmd}: {flag} requires a value", cmd="stream", flag="--sensors"), file=sys.stderr)
        sys.exit(2)
    if rest:
        print(t("diting {cmd}: unknown option {opt!r}", cmd="stream", opt=rest[0]), file=sys.stderr)
        sys.exit(2)
    sensors = _parse_sensors(sensors_raw)
    return {
        "notify": notify,
        "out_path": out_path,
        "gateway_override": gateway_override,
        "wan_override": wan_override,
        "duration_s": duration_s,
        "sensors": sensors,
    }


async def _run_stream(
    args: list[str],
    *,
    scene_source: str = "default",
    ble_presence_gate_s: float = 5.0,
    lan_active_probe: bool = False,
    lan_upnp_fetch: bool = True,
    notify_default: bool = False,
    _parsed: dict | None = None,
) -> None:
    """Long-running headless event stream, driven by `CaptureEngine`.

    Emits canonical event-log JSONL to stdout (or ``--out path.jsonl``).
    ``--sensors`` selects which sensors the engine drives (default
    ``wifi,latency,rf``); ``--duration D`` bounds the run; ``--notify``
    raises macOS alerts. ``scene_source`` / the scene-derived gate + LAN
    knobs are threaded from ``main()`` so the engine wires the same
    sensitivity the TUI would.
    """
    parsed = (
        _parsed
        if _parsed is not None
        else _parse_stream_args(args, notify_default=notify_default)
    )
    if parsed is None:
        return
    notify = parsed["notify"]
    out_path = parsed["out_path"]
    gateway_override = parsed["gateway_override"]
    wan_override = parsed["wan_override"]
    duration_s = parsed["duration_s"]
    sensors = parsed["sensors"]

    from ..capture import CaptureEngine

    backend = _backend.get_wifi_backend()()
    inv = load_inventory()
    logger = (
        EventLogger.to_path(out_path) if out_path
        else EventLogger.to_stdout()
    )
    engine_started = False
    try:
        # Resolve a BLE-capable helper only when BLE is actually requested, so
        # the common no-BLE stream never pays the lookup. find_helper() does not
        # trigger a LaunchServices permission prompt (that is the TUI's job).
        ble_helper_path: str | None = None
        if "ble" in sensors:
            from .. import _helper
            cand = _helper.find_helper()
            if cand is not None and _helper.has_ble_scan_subcommand(cand):
                ble_helper_path = cand

        engine = CaptureEngine(
            backend, inv,
            logger=logger,
            sensors=sensors,
            scene_source=scene_source,
            ble_helper_path=ble_helper_path,
            ble_presence_gate_s=ble_presence_gate_s,
            lan_active_probe=lan_active_probe,
            lan_upnp_fetch=lan_upnp_fetch,
            scan_interval=_scan_interval(),
            gateway_override=gateway_override,
            wan_override=wan_override,
            notify=notify,
        )
        # Run the engine in a task so a SIGTERM (e.g. `diting capture stop`)
        # cancels it cleanly — the engine's teardown then flushes + closes the
        # logger, producing a COMPLETE capture rather than a truncated one.
        import signal as _signal
        loop = asyncio.get_running_loop()
        sigterm_fired = False
        run_task = asyncio.create_task(engine.run(duration_s=duration_s))
        engine_started = True

        def _on_sigterm() -> None:
            nonlocal sigterm_fired
            sigterm_fired = True
            run_task.cancel()

        try:
            loop.add_signal_handler(_signal.SIGTERM, _on_sigterm)
        except (NotImplementedError, RuntimeError):
            pass  # signal handlers unavailable (non-main thread / platform)
        try:
            await run_task
        except asyncio.CancelledError:
            if not run_task.done():
                run_task.cancel()
            try:
                await run_task
            except asyncio.CancelledError:
                pass
            if not sigterm_fired:
                raise
        finally:
            try:
                loop.remove_signal_handler(_signal.SIGTERM)
            except (NotImplementedError, ValueError, RuntimeError):
                pass
    finally:
        if not engine_started:
            try:
                logger.close()
            except Exception:  # noqa: BLE001
                pass


def _parse_sensors(raw: str | None, *, raise_on_error: bool = False) -> set[str]:
    """Parse ``--sensors a,b,…`` into a set. ``all`` expands to every
    sensor; default (flag absent) is the historical ``wifi,latency,rf``.
    An unknown token is a usage error (exit 2) unless ``raise_on_error=True``."""
    from ..capture import ALL_SENSORS
    if raw is None:
        return {"wifi", "latency", "rf"}
    out: set[str] = set()
    for tok in raw.split(","):
        tok = tok.strip().lower()
        if not tok:
            continue
        if tok == "all":
            out.update(ALL_SENSORS)
            continue
        if tok not in ALL_SENSORS:
            valid = ", ".join((*ALL_SENSORS, "all"))
            if raise_on_error:
                raise ValueError(f"unknown sensor {tok!r}; valid: {valid}")
            print(t(
                "diting stream: unknown sensor {tok!r}; valid: {valid}",
                tok=tok, valid=valid,
            ), file=sys.stderr)
            sys.exit(2)
        out.add(tok)
    if not out:
        valid = ", ".join((*ALL_SENSORS, "all"))
        if raise_on_error:
            raise ValueError(f"empty --sensors list; valid: {valid}")
        print(
            t("diting stream: --sensors requires at least one sensor ({valid})", valid=valid),
            file=sys.stderr,
        )
        sys.exit(2)
    return out


# ---------- calibrate ----------

async def _run_calibrate(args: list[str]) -> None:
    """Record ``duration_s`` of RSSI samples per visible BSSID and
    persist the result to ``./diting-baseline.json``.

    Used by EnvironmentMonitor to override the adaptive baseline
    with a fixed "empty-room" σ, which makes the ``stable`` /
    ``active`` / ``quiet`` qualifier on the diagnostic line
    meaningful.
    """
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_render_help("calibrate"), end="")
        return
    duration_s = 300
    dur_present, raw = _pop_arg_value(rest, "--duration")
    if dur_present:
        if raw is None or not raw.strip() or raw.strip().startswith("--"):
            print(t("diting {cmd}: {flag} requires a value", cmd="calibrate", flag="--duration"), file=sys.stderr)
            sys.exit(2)
        stripped = raw.strip()
        try:
            if stripped.startswith("-"):
                import math
                fval = float(stripped)
                if not math.isfinite(fval):
                    raise ValueError(stripped)
                parsed_duration = int(round(fval))
            else:
                parsed_duration = int(round(_parse_duration_seconds(stripped)))
        except (ValueError, OverflowError):
            print(
                t("diting calibrate: --duration expects a duration like 300 or 5m (got {raw!r})", raw=raw),
                file=sys.stderr,
            )
            sys.exit(2)
        if parsed_duration <= 0:
            print(
                t("diting calibrate: --duration must be a positive duration (got {raw!r})", raw=raw),
                file=sys.stderr,
            )
            sys.exit(2)
        duration_s = max(10, parsed_duration)
    if rest:
        print(t("diting {cmd}: unknown option {opt!r}", cmd="calibrate", opt=rest[0]), file=sys.stderr)
        sys.exit(2)

    backend = _backend.get_wifi_backend()()
    poller = WiFiPoller(backend)
    samples: dict[str, list[int]] = defaultdict(list)
    deadline = time.monotonic() + duration_s
    print(t("Calibrating environment baseline ({n}s remaining)...", n=duration_s),
          flush=True)
    last_print = time.monotonic()

    import contextlib
    try:
        async with contextlib.aclosing(poller.events()) as stream:
            async for event in stream:
                if time.monotonic() >= deadline:
                    break
                if isinstance(event, ConnectionUpdate):
                    conn = event.connection
                    if conn is not None and conn.bssid and conn.rssi_dbm is not None:
                        samples[conn.bssid.lower()].append(int(conn.rssi_dbm))
                elif isinstance(event, ScanUpdate):
                    for r in event.results:
                        if r.bssid and r.rssi_dbm is not None:
                            samples[r.bssid.lower()].append(int(r.rssi_dbm))
                now = time.monotonic()
                if now - last_print >= 30:
                    last_print = now
                    remaining = max(0, int(deadline - now))
                    print(t(
                        "Calibrating environment baseline ({n}s remaining)...",
                        n=remaining,
                    ), flush=True)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print(t("Calibration cancelled."))
        sys.exit(130)

    if not samples:
        print(t("No samples captured — leave the radio on a single network and retry."))
        return
    path = write_calibration(samples)
    print(t("Baseline saved to {path}", path=path))


