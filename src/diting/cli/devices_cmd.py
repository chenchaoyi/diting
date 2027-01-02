"""``diting devices`` CLI subcommand — review online/7d devices & manage trust."""

from __future__ import annotations

import json
import math
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..familiarity import (
    FamiliarityStore,
    _is_stale_raw_ble_key,
    default_store_path,
)
from ..i18n import t
from ..oui import load_ouis_layered, lookup_oui_vendor
from ..weekly_report import (
    _clean_ble_familiarity_ident,
    _format_dwell,
    _ip_in_subnet_spec,
    _is_locally_administered_mac,
    _local_self_names,
    build_weekly_report,
    compact_weekly_summary,
)
from . import registry as _registry

_MAC_RE = re.compile(r"^[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}$")
_IPV4_RE = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _device_todo_hint(item: dict[str, Any]) -> str | None:
    trust = item.get("trust_state")
    if trust == "confirmed":
        return None
    if trust == "suspicious":
        ip = item.get("ip")
        if ip:
            return t(
                "Marked suspicious — block {mac} in your router settings or change your Wi-Fi password if unfamiliar.",
                mac=item.get("raw_id") or ip,
            )
        return t("Marked suspicious — block this device in your router settings if unfamiliar.")
    if item.get("kind") == "lan":
        if item.get("is_randomised_mac") and not item.get("alias") and not item.get("label"):
            return t(
                "Private randomized Wi-Fi MAC — match the IP in your phone/tablet Wi-Fi settings, then Confirm if yours."
            )
        if item.get("vendor") or item.get("label"):
            return t(
                "Confirm if this belongs to your household/office, or Flag to track it as suspicious."
            )
        return t("Unrecognized LAN peer — inspect its IP/MAC on your router DHCP list, then Confirm or Flag.")
    return t("Recurring nearby BLE peripheral — Confirm if owned by you, or Flag if unexpected.")


def build_devices_inventory(
    *,
    days: float = 7.0,
    now: datetime | None = None,
    familiarity_path: Path | None = None,
    daemon_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge live ``daemon-inventory.json`` hosts with 7d ``FamiliarityStore``
    records, applying active-subnet home scoping so counts align 1:1 with
    ``weekly_report``."""
    ref_local = (
        datetime.now().astimezone()
        if now is None
        else (now.astimezone() if now.tzinfo is None else now)
    )
    cutoff_local = ref_local - timedelta(seconds=max(0.01, float(days)) * 86400.0)
    cutoff_day = cutoff_local.date().isoformat()
    ref_day = ref_local.date().isoformat()

    inv = daemon_inventory
    if inv is None and familiarity_path is None:
        try:
            from ..daemon import read_daemon_inventory

            inv = read_daemon_inventory(max_age_s=60.0)
        except Exception:  # noqa: BLE001
            inv = None

    active_scene: str | None = None
    active_ssid: str | None = None
    active_subnet: str | None = None
    live_lan_by_mac: dict[str, dict[str, Any]] = {}
    if isinstance(inv, dict):
        if isinstance(inv.get("scene"), str):
            active_scene = inv["scene"]
        if isinstance(inv.get("ssid"), str):
            active_ssid = inv["ssid"]
        if isinstance(inv.get("subnet"), str):
            active_subnet = inv["subnet"]
        for raw_h in inv.get("lan_hosts") or ():
            if isinstance(raw_h, dict) and isinstance(raw_h.get("mac"), str):
                mac = raw_h["mac"].strip().lower()
                if mac:
                    live_lan_by_mac[mac] = raw_h

    fam_file = familiarity_path if familiarity_path is not None else default_store_path()
    records: dict[str, Any] = {}
    if fam_file.is_file():
        try:
            doc = json.loads(fam_file.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                nested = doc.get("records")
                records = nested if isinstance(nested, dict) else doc
        except (OSError, ValueError):
            records = {}

    ma_l, ma_m, ma_s = load_ouis_layered()
    self_names = _local_self_names()
    live_macs = set(live_lan_by_mac.keys())
    items_by_key: dict[str, dict[str, Any]] = {}

    # 1. Populate from FamiliarityStore records inside window.
    for key, raw in records.items():
        if not isinstance(key, str) or not isinstance(raw, dict):
            continue
        if (
            key.startswith("alert:")
            or key.startswith("ble:vg:")
            or _is_stale_raw_ble_key(key)
        ):
            continue
        kind = str(raw.get("kind") or "")
        if kind not in ("lan", "ble"):
            continue
        ident = key.split(":", 1)[1] if ":" in key else key
        ident_l = ident.lower() if kind == "lan" else ident
        norm_key = f"lan:{ident_l}" if kind == "lan" else key

        ble_label: str | None = None
        if kind == "ble":
            ble_label, is_noise = _clean_ble_familiarity_ident(ident)
            if is_noise or ble_label is None or ble_label.lower() in self_names:
                continue

        last_str = raw.get("last_seen")
        if not isinstance(last_str, str):
            continue
        try:
            last_parsed = datetime.fromisoformat(last_str)
            last_dt = (
                last_parsed.replace(tzinfo=cutoff_local.tzinfo)
                if last_parsed.tzinfo is None
                else last_parsed.astimezone(cutoff_local.tzinfo)
            )
        except ValueError:
            continue
        if last_dt < cutoff_local and ident_l not in live_macs:
            continue

        is_new = False
        first_str = raw.get("first_seen_ever")
        if isinstance(first_str, str):
            try:
                fp = datetime.fromisoformat(first_str)
                fdt = (
                    fp.replace(tzinfo=cutoff_local.tzinfo)
                    if fp.tzinfo is None
                    else fp.astimezone(cutoff_local.tzinfo)
                )
                is_new = fdt >= cutoff_local
            except ValueError:
                is_new = False

        raw_days = raw.get("days")
        days_in_win = (
            sorted(
                d for d in raw_days
                if isinstance(d, str) and cutoff_day <= d <= ref_day
            )
            if isinstance(raw_days, list)
            else []
        )
        days_seen = max(1, len(days_in_win))
        raw_dwell = raw.get("dwell_ewma_s")
        dwell_s = (
            round(float(raw_dwell), 1)
            if isinstance(raw_dwell, (int, float))
            and not isinstance(raw_dwell, bool)
            and math.isfinite(float(raw_dwell))
            and float(raw_dwell) >= 0
            else 0.0
        )
        sightings = int(raw.get("total_sightings") or 0)

        raw_scenes = raw.get("scenes_seen")
        scenes_seen = (
            {s for s in raw_scenes if isinstance(s, str) and s}
            if isinstance(raw_scenes, list)
            else set()
        )
        rec_ssid = (
            raw.get("last_ssid").strip()
            if isinstance(raw.get("last_ssid"), str) and raw.get("last_ssid").strip()
            else None
        )
        last_ip = (
            raw.get("last_ip").strip()
            if isinstance(raw.get("last_ip"), str) and raw.get("last_ip").strip()
            else None
        )
        is_live_here = kind == "lan" and ident_l in live_macs
        if kind == "lan" and active_scene == "home":
            if scenes_seen and "home" not in scenes_seen:
                continue
            if (
                not scenes_seen
                and active_ssid
                and rec_ssid
                and rec_ssid != active_ssid
            ):
                continue
            if not is_live_here and active_subnet:
                if last_ip and not _ip_in_subnet_spec(last_ip, active_subnet):
                    continue
                if not scenes_seen and not rec_ssid and not last_ip:
                    continue
            elif (
                not is_live_here
                and active_ssid
                and live_macs
                and not scenes_seen
                and not rec_ssid
                and not last_ip
            ):
                continue

        raw_ts = raw.get("trust_state")
        trusted = bool(raw.get("trusted", False)) or raw_ts == "confirmed"
        trust_state = (
            "confirmed"
            if trusted
            else ("suspicious" if raw_ts == "suspicious" else "unconfirmed")
        )
        if kind == "ble" and not trusted and days_seen < 2 and trust_state != "suspicious":
            continue

        live_h = live_lan_by_mac.get(ident_l) if kind == "lan" else None
        is_gw = bool(live_h.get("is_gateway")) if live_h else False
        is_self = bool(live_h.get("is_self")) if live_h else False
        if is_gw or is_self:
            trust_state = "confirmed"

        alias = (
            raw.get("alias").strip()
            if isinstance(raw.get("alias"), str) and raw.get("alias").strip()
            else None
        )
        live_label = None
        if live_h is not None:
            for cand in (
                live_h.get("upnp_friendly_name"),
                live_h.get("bonjour_name"),
                live_h.get("nbns_name"),
                live_h.get("hostname"),
            ):
                if isinstance(cand, str) and cand.strip():
                    live_label = cand.strip()
                    break
        label = (
            live_label
            or (
                raw.get("label").strip()
                if isinstance(raw.get("label"), str) and raw.get("label").strip()
                else None
            )
        )
        dev_cls = (
            (
                live_h.get("device_class")
                if live_h and isinstance(live_h.get("device_class"), str)
                else None
            )
            or (
                raw.get("device_class").strip()
                if isinstance(raw.get("device_class"), str) and raw.get("device_class").strip()
                else None
            )
        )
        ip = (
            str(live_h["ip"]).strip()
            if (live_h and isinstance(live_h.get("ip"), str) and live_h["ip"].strip())
            else last_ip
        )

        is_random = False
        vendor: str | None = None
        if kind == "lan":
            is_random = _is_locally_administered_mac(ident_l)
            vendor = (
                (live_h.get("vendor") if live_h and isinstance(live_h.get("vendor"), str) else None)
                or lookup_oui_vendor(ident_l, ma_l=ma_l, ma_m=ma_m, ma_s=ma_s)
            )
            short_mac = f"{ident_l[:5]}…{ident_l[-5:]}" if len(ident_l) >= 17 else ident_l
            display_name = (
                alias
                or label
                or (
                    f"{t('Private Wi-Fi Device')} ({short_mac})"
                    if (is_random and not vendor)
                    else (f"{vendor} ({short_mac})" if vendor else ident_l)
                )
            )
        else:
            assert ble_label is not None
            display_name = alias or ble_label

        item: dict[str, Any] = {
            "key": norm_key,
            "kind": kind,
            "raw_id": ident_l if kind == "lan" else ident,
            "display_name": display_name,
            "alias": alias,
            "label": label,
            "vendor": vendor,
            "device_class": dev_cls,
            "ip": ip,
            "active_now": is_live_here,
            "is_new": is_new,
            "is_randomised_mac": is_random,
            "is_gateway": is_gw,
            "is_self": is_self,
            "trust_state": trust_state,
            "days_seen": days_seen,
            "dwell_ewma_s": dwell_s,
            "total_sightings": sightings,
            "last_seen": (
                str(live_h["last_seen"])
                if (live_h and isinstance(live_h.get("last_seen"), str))
                else last_str
            ),
        }
        item["todo_hint"] = _device_todo_hint(item)
        items_by_key[norm_key] = item

    # 2. Include any brand-new online LAN host from `daemon-inventory.json` not
    # yet flushed into `diting-familiarity.json`.
    for mac, live_h in live_lan_by_mac.items():
        norm_key = f"lan:{mac}"
        if norm_key in items_by_key:
            continue
        is_gw = bool(live_h.get("is_gateway"))
        is_self = bool(live_h.get("is_self"))
        is_random = bool(live_h.get("is_randomised_mac")) or _is_locally_administered_mac(mac)
        vendor = (
            live_h.get("vendor")
            if isinstance(live_h.get("vendor"), str) and live_h.get("vendor")
            else lookup_oui_vendor(mac, ma_l=ma_l, ma_m=ma_m, ma_s=ma_s)
        )
        alias = (
            live_h.get("alias").strip()
            if isinstance(live_h.get("alias"), str) and live_h.get("alias").strip()
            else None
        )
        label: str | None = None
        for cand in (
            live_h.get("upnp_friendly_name"),
            live_h.get("bonjour_name"),
            live_h.get("nbns_name"),
            live_h.get("hostname"),
        ):
            if isinstance(cand, str) and cand.strip():
                label = cand.strip()
                break
        raw_ts = live_h.get("trust_state")
        trust_state = (
            "confirmed"
            if (is_gw or is_self or raw_ts == "confirmed")
            else ("suspicious" if raw_ts == "suspicious" else "unconfirmed")
        )
        short_mac = f"{mac[:5]}…{mac[-5:]}" if len(mac) >= 17 else mac
        display_name = (
            alias
            or label
            or (
                f"{t('Private Wi-Fi Device')} ({short_mac})"
                if (is_random and not vendor)
                else (f"{vendor} ({short_mac})" if vendor else mac)
            )
        )
        item = {
            "key": norm_key,
            "kind": "lan",
            "raw_id": mac,
            "display_name": display_name,
            "alias": alias,
            "label": label,
            "vendor": vendor,
            "device_class": (
                live_h.get("device_class")
                if isinstance(live_h.get("device_class"), str)
                else None
            ),
            "ip": live_h.get("ip") if isinstance(live_h.get("ip"), str) else None,
            "active_now": True,
            "is_new": True,
            "is_randomised_mac": is_random,
            "is_gateway": is_gw,
            "is_self": is_self,
            "trust_state": trust_state,
            "days_seen": 1,
            "dwell_ewma_s": 0.0,
            "total_sightings": 1,
            "last_seen": (
                str(live_h.get("last_seen"))
                if isinstance(live_h.get("last_seen"), str)
                else ref_local.isoformat()
            ),
        }
        item["todo_hint"] = _device_todo_hint(item)
        items_by_key[norm_key] = item

    def _sort_key(d: dict[str, Any]) -> tuple[Any, ...]:
        state_rank = (
            2
            if d["trust_state"] == "suspicious"
            else (1 if d["trust_state"] == "unconfirmed" else 0)
        )
        return (
            state_rank,
            1 if d.get("active_now") else 0,
            1 if d.get("kind") == "lan" else 0,
            int(d.get("days_seen") or 1),
            1 if (d.get("alias") or d.get("label") or d.get("vendor")) else 0,
            float(d.get("dwell_ewma_s") or 0.0),
        )

    ordered = sorted(items_by_key.values(), key=_sort_key, reverse=True)
    unconf_lan = sum(
        1
        for d in ordered
        if d["kind"] == "lan"
        and d["trust_state"] != "confirmed"
        and not d.get("is_self")
        and not d.get("is_gateway")
    )
    active_unconf_lan = sum(
        1
        for d in ordered
        if d["kind"] == "lan"
        and d.get("active_now")
        and d["trust_state"] != "confirmed"
        and not d.get("is_self")
        and not d.get("is_gateway")
    )
    suspicious_count = sum(1 for d in ordered if d["trust_state"] == "suspicious")
    online_lan_count = sum(1 for d in ordered if d["kind"] == "lan" and d.get("active_now"))

    return {
        "generated_at": ref_local.isoformat(),
        "days": float(days),
        "scene": active_scene,
        "ssid": active_ssid,
        "subnet": active_subnet,
        "counts": {
            "total": len(ordered),
            "online_lan": online_lan_count,
            "unconfirmed_lan": unconf_lan,
            "active_unconfirmed_lan": active_unconf_lan,
            "suspicious": suspicious_count,
            "confirmed": sum(1 for d in ordered if d["trust_state"] == "confirmed"),
        },
        "devices": ordered,
    }


def _resolve_device_key(
    target: str,
    *,
    inventory: dict[str, Any],
) -> tuple[str, str]:
    """Resolve user-supplied ``<ID>`` (full key, bare MAC, or active IPv4) to
    ``(familiarity_key, kind)``."""
    clean = target.strip()
    if not clean:
        raise ValueError(t("device identifier must not be empty"))
    if clean.startswith("lan:"):
        mac = clean[4:].strip().lower()
        if not mac:
            raise ValueError(t("invalid LAN device key {val!r}", val=target))
        return f"lan:{mac}", "lan"
    if clean.startswith(("ble:", "ap:", "bonjour:")):
        kind = clean.split(":", 1)[0]
        return clean, kind
    if _MAC_RE.match(clean):
        return f"lan:{clean.lower()}", "lan"
    if _IPV4_RE.match(clean):
        # Match active online LAN host first, then unique 7d IP match.
        devs = inventory.get("devices") or []
        active_matches = [
            d for d in devs if d.get("kind") == "lan" and d.get("active_now") and d.get("ip") == clean
        ]
        if len(active_matches) == 1:
            return str(active_matches[0]["key"]), "lan"
        any_matches = [
            d for d in devs if d.get("kind") == "lan" and d.get("ip") == clean
        ]
        if len(any_matches) == 1:
            return str(any_matches[0]["key"]), "lan"
        raise ValueError(
            t("could not uniquely resolve IP {ip} to a known LAN MAC", ip=clean)
        )
    # Check exact raw_id match in current inventory (e.g. BLE sub-id).
    for d in inventory.get("devices") or ():
        if d.get("raw_id") == clean or d.get("key") == clean:
            return str(d["key"]), str(d.get("kind") or "lan")
    raise ValueError(
        t(
            "unrecognized device identifier {val!r} (pass a MAC address, active IP, or lan:/ble: key)",
            val=target,
        )
    )


def _refresh_cached_daemon_weekly_summary() -> None:
    """Best-effort immediate refresh of ``daemon-status.json`` ``weekly_summary``
    so Menu Bar pills reflect trust mutations in <50ms without waiting 5s."""
    try:
        from ..daemon import (
            daemon_logs_dir,
            daemon_status_path,
            read_daemon_inventory,
            state_dir,
            write_daemon_status,
        )

        base = state_dir()
        st_path = daemon_status_path(base)
        if not st_path.is_file():
            return
        doc = json.loads(st_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict) or not isinstance(doc.get("weekly_summary"), dict):
            return
        inv = read_daemon_inventory(base, max_age_s=60.0)
        active_macs: frozenset[str] | None = None
        active_subnet: str | None = None
        if isinstance(inv, dict):
            if isinstance(inv.get("subnet"), str):
                active_subnet = inv["subnet"]
            if isinstance(inv.get("lan_hosts"), list):
                active_macs = frozenset(
                    str(h.get("mac")).strip().lower()
                    for h in inv["lan_hosts"]
                    if isinstance(h, dict) and h.get("mac")
                )
        rep = build_weekly_report(
            logs_dirs=[daemon_logs_dir(base)],
            active_scene=doc.get("scene") if isinstance(doc.get("scene"), str) else None,
            active_ssid=doc.get("ssid") if isinstance(doc.get("ssid"), str) else None,
            active_subnet=active_subnet,
            active_lan_macs=active_macs,
        )
        doc["weekly_summary"] = compact_weekly_summary(rep)
        doc["updated_at"] = datetime.now(timezone.utc).astimezone().isoformat()
        write_daemon_status(doc, root=base)
    except Exception:  # noqa: BLE001 — fail-soft
        pass


def _run_devices(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("devices"), end="")
        return

    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    unconf_only = "--unconfirmed" in rest
    rest = [a for a in rest if a != "--unconfirmed"]
    susp_only = "--suspicious" in rest
    rest = [a for a in rest if a != "--suspicious"]
    active_only = "--active" in rest
    rest = [a for a in rest if a != "--active"]

    alias_present, alias_val = _registry._pop_arg_value(rest, "--alias")
    if alias_present and alias_val is None:
        _registry._emit_cli_error(
            t("diting devices: --alias requires a value"),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    days_present, days_raw = _registry._pop_arg_value(rest, "--days")
    days = 7.0
    if days_present:
        if days_raw is None:
            _registry._emit_cli_error(
                t("diting devices: --days requires a positive number"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            days = float(days_raw)
        except ValueError:
            days = -1.0
        if not math.isfinite(days) or days <= 0 or days > 36500:
            _registry._emit_cli_error(
                t("diting devices: --days must be in (0, 36500], got {val!r}", val=days_raw),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    action = "list"
    if rest and not rest[0].startswith("-"):
        action = rest.pop(0)

    if action == "list":
        if rest:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="devices", opt=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        inv = build_devices_inventory(days=days)
        devs = list(inv["devices"])
        if unconf_only:
            devs = [
                d
                for d in devs
                if d["trust_state"] != "confirmed"
                and not d.get("is_self")
                and not d.get("is_gateway")
            ]
        if susp_only:
            devs = [d for d in devs if d["trust_state"] == "suspicious"]
        if active_only:
            devs = [d for d in devs if d.get("active_now")]
        out = {**inv, "devices": devs}
        if json_mode:
            print(json.dumps(out, ensure_ascii=False))
            return
        counts = inv["counts"]
        print(
            t(
                "Devices (last {days:g}d): {online} online LAN · {unconf} unconfirmed · {susp} suspicious",
                days=days,
                online=counts["online_lan"],
                unconf=counts["unconfirmed_lan"],
                susp=counts["suspicious"],
            )
        )
        if not devs:
            print("  " + t("(no matching devices)"))
            return
        for d in devs:
            badge = "ONLINE" if d.get("active_now") else f"{d['days_seen']}d"
            state = t(str(d["trust_state"]))
            ip_part = f" · {d['ip']}" if d.get("ip") else ""
            dwell = _format_dwell(float(d.get("dwell_ewma_s") or 0.0))
            print(
                f"  [{d['kind'].upper()}:{badge:<6}] {d['display_name']}{ip_part}  "
                f"({d['raw_id']}) · {dwell} · {state}"
            )
            hint = d.get("todo_hint")
            if isinstance(hint, str) and hint and d["trust_state"] != "confirmed":
                print(f"                  -> {hint}")
        return

    if action == "trust-active":
        if rest:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="devices", opt=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        inv = build_devices_inventory(days=days)
        store = FamiliarityStore(default_store_path())
        confirmed_keys: list[str] = []
        for d in inv["devices"]:
            if (
                d.get("kind") == "lan"
                and d.get("active_now")
                and d.get("trust_state") != "confirmed"
                and not d.get("is_self")
                and not d.get("is_gateway")
            ):
                store.set_trust_state(str(d["key"]), "confirmed", kind="lan")
                confirmed_keys.append(str(d["key"]))
        if confirmed_keys:
            store.flush()
            _refresh_cached_daemon_weekly_summary()
        updated = build_devices_inventory(days=days)
        payload = {
            "ok": True,
            "action": "trust-active",
            "confirmed_count": len(confirmed_keys),
            "confirmed_keys": confirmed_keys,
            "counts": updated["counts"],
        }
        if json_mode:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(
                t(
                    "Confirmed {n} active online LAN device(s).",
                    n=len(confirmed_keys),
                )
            )
        return

    if action in ("trust", "flag", "reset"):
        if not rest or rest[0].startswith("-"):
            _registry._emit_cli_error(
                t("diting devices {action}: device identifier required", action=action),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        raw_target = rest.pop(0)
        if rest:
            _registry._emit_cli_error(
                t("diting {cmd}: unknown option {opt!r}", cmd="devices", opt=rest[0]),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        inv = build_devices_inventory(days=days)
        try:
            key, kind = _resolve_device_key(raw_target, inventory=inv)
        except ValueError as exc:
            _registry._emit_cli_error(
                f"diting devices {action}: {exc}",
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        new_state = (
            "confirmed"
            if action == "trust"
            else ("suspicious" if action == "flag" else "unconfirmed")
        )
        store = FamiliarityStore(default_store_path())
        store.set_trust_state(key, new_state, kind=kind)
        if alias_present:
            store.set_alias(key, alias_val, kind=kind)
        store.flush()
        _refresh_cached_daemon_weekly_summary()
        updated = build_devices_inventory(days=days)
        payload = {
            "ok": True,
            "action": action,
            "key": key,
            "kind": kind,
            "trust_state": new_state,
            "alias": store.alias_for(key),
            "counts": updated["counts"],
        }
        if json_mode:
            print(json.dumps(payload, ensure_ascii=False))
        else:
            print(
                t(
                    "Device {key} marked as {state}.",
                    key=key,
                    state=t(new_state),
                )
            )
        return

    _registry._emit_cli_error(
        t(
            "diting devices: unknown action {act!r} (expected list, trust, flag, reset, or trust-active)",
            act=action,
        ),
        json_mode=json_mode,
        code=2,
    )
    sys.exit(2)
