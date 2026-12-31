"""Global CLI flag extractors and startup option resolvers."""

from __future__ import annotations

import os
import sys
from datetime import datetime

from .. import i18n
from ..i18n import t
from . import _backend
from .registry import _KNOWN_SUBCOMMANDS

def _extract_lang_arg(argv: list[str]) -> str | None:
    """Pop ``--lang`` and its value from ``argv`` in place.

    Supports both ``--lang zh`` and ``--lang=zh`` forms. Returns the
    value, or ``None`` if the flag is absent. An invalid value triggers
    SystemExit so the caller does not have to repeat the validation.
    """
    for i, arg in enumerate(argv):
        if arg == "--lang":
            if i + 1 >= len(argv):
                print("--lang requires a value (en|zh)", file=sys.stderr)
                sys.exit(2)
            value = argv[i + 1]
            del argv[i:i + 2]
            return _validate_lang(value)
        if arg.startswith("--lang="):
            value = arg.split("=", 1)[1]
            del argv[i]
            return _validate_lang(value)
    return None


def _validate_lang(value: str) -> str:
    if value not in (i18n.EN, i18n.ZH):
        print(f"unknown language {value!r}; expected en or zh", file=sys.stderr)
        sys.exit(2)
    return value


# Sentinel for "user said --log but did not supply a path → use a
# timestamped default in the current directory". Distinct from None
# (flag absent) and from a regular path string.
_LOG_DEFAULT = object()


def _extract_log_arg(argv: list[str]) -> str | object | None:
    """Pop ``--log`` and (optionally) its value from ``argv`` in place.

    Three return shapes:

    * ``None`` — flag absent.
    * ``_LOG_DEFAULT`` sentinel — flag present without an explicit
      value (``diting --log``, or ``--log`` followed by a
      subcommand / another flag). Caller resolves to a timestamped
      default file in the cwd.
    * ``str`` — explicit ``--log path`` or ``--log=path``.

    Heuristic for "is the next token a path or a subcommand": if it
    begins with ``-`` (another flag) or matches one of the known
    subcommands we recognise, treat ``--log`` as no-value. Anything
    else is taken as a path. This is the same trick argparse uses
    for ``nargs='?'`` and works for the cases the CLI actually
    sees.
    """
    for i, arg in enumerate(argv):
        if arg == "--log":
            nxt = argv[i + 1] if i + 1 < len(argv) else None
            takes_value = (
                nxt is not None
                and not nxt.startswith("-")
                and nxt not in _KNOWN_SUBCOMMANDS
            )
            if takes_value:
                value: str | object = argv[i + 1]
                del argv[i:i + 2]
            else:
                value = _LOG_DEFAULT
                del argv[i]
            return value
        if arg.startswith("--log="):
            value = arg.split("=", 1)[1]
            del argv[i]
            return value or _LOG_DEFAULT
    return None


def _default_log_path() -> str:
    """Filesystem-safe timestamped default in the current directory.

    Uses local time (the user reads filenames in their own
    timezone) and replaces colons with hyphens so the file works
    on macOS / Linux / case-insensitive shares without quoting.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"diting-{stamp}.jsonl"


def _resolve_log_path(cli_value: str | object | None) -> str | None:
    """Materialise the final log path string.

    Resolution order:
      1. CLI flag with explicit path → that path.
      2. CLI flag with no value (sentinel) → timestamped default.
      3. DITING_LOG env var matching ``auto`` (any case) →
         timestamped default. Useful in shells that do not pass
         positional flags easily (cron, launchd plist).
      4. DITING_LOG env var with a path → that path.
      5. Otherwise → None (logging disabled).

    A blank env var is treated as "off" so a parent shell can
    disable logging with ``DITING_LOG= diting`` even when
    the profile sets it globally.
    """
    if isinstance(cli_value, str) and cli_value:
        return os.path.expanduser(cli_value)
    if cli_value is _LOG_DEFAULT:
        return _default_log_path()
    env = (os.environ.get("DITING_LOG") or "").strip()
    if not env:
        return None
    if env.lower() == "auto":
        return _default_log_path()
    return os.path.expanduser(env)


def _extract_ble_presence_gate_arg(argv: list[str]) -> float | None:
    """Pop ``--ble-presence-gate <duration>`` from ``argv`` in place.

    Returns seconds (float), or ``None`` if the flag is absent (caller
    then falls back to ``DITING_BLE_PRESENCE_GATE`` env var, then to
    the BLEPoller default of 5.0 s).

    Accepts both ``--ble-presence-gate 5s`` and
    ``--ble-presence-gate=5s`` forms. Duration syntax is the same
    ``<int><unit>`` shape ``diting analyze --since`` accepts (``5s``,
    ``30s``, ``2m``, ``1h``); ``0`` (no unit) is also accepted as a
    shortcut for ``0s`` since "disable the gate" is a common ask.

    Invalid input triggers SystemExit so the caller does not have to
    repeat the validation.
    """
    from .. import analyze
    raw: str | None = None
    for i, arg in enumerate(argv):
        if arg == "--ble-presence-gate":
            if i + 1 >= len(argv):
                print(t(
                    "--ble-presence-gate requires a duration "
                    "(e.g. --ble-presence-gate 5s)",
                ), file=sys.stderr)
                sys.exit(2)
            raw = argv[i + 1]
            del argv[i:i + 2]
            break
        if arg.startswith("--ble-presence-gate="):
            raw = arg.split("=", 1)[1]
            del argv[i]
            break
    if raw is None:
        return None
    if raw == "0":
        return 0.0
    try:
        return analyze.parse_since(raw).total_seconds()
    except ValueError as exc:
        print(t(
            "--ble-presence-gate: invalid duration {raw!r}: {exc}",
            raw=raw, exc=str(exc),
        ), file=sys.stderr)
        sys.exit(2)



def _gateway_mac_for_router_ip(router_ip: str | None) -> str | None:
    """Look up the gateway MAC by reading ``arp -an``. Used at scene
    resolution time to match a ``scenes.yaml`` `gateway_mac` entry.

    Best-effort: returns None if the ARP cache doesn't know the
    gateway (which is normal right after boot, before any traffic
    flows). The caller falls back to SSID-only matching.
    """
    if not router_ip:
        return None
    try:
        from ..lan import _read_arp_cache
        for ip, mac, _iface in _read_arp_cache():
            if ip == router_ip:
                return mac
    except Exception:
        # ARP subprocess may fail (no permissions / no /usr/sbin/arp).
        # Scene resolution must not crash startup over this.
        return None
    return None


def _resolve_scene_at_startup(
    cli_value: str | None,
    *,
    backend: object | None = None,
) -> tuple[str, str, str | None]:
    """Run the full 5-tier scene resolution at process startup.

    Returns ``(scene_name, scene_source, banner_text_or_none)``.
    Banner text is non-None only when scene was resolved by yaml or
    auto — explicit user choices (cli / env) are silent.

    Tiers, highest-priority first:

    1. CLI `--scene` flag.
    2. `DITING_SCENE` env var.
    3. `scenes.yaml` SSID / gateway_mac match.
    4. Auto-detect heuristic on the current connection.
    5. Default `home`.

    Steps 3-4 require a synchronous ``MacOSWiFiBackend.get_connection()``
    call. Pass an existing ``backend`` instance to share its connection cache
    and avoid spawning a second helper probe during daemon startup.
    """
    from .. import scene as _scene_mod
    # Step 1+2+5 — pure-function pass through scene.resolve_scene.
    scene_name, source = _scene_mod.resolve_scene(cli_value)
    if source != _scene_mod.SOURCE_DEFAULT:
        # cli or env decided; skip yaml + heuristic.
        return scene_name, source, None

    # Step 3+4: sync read of current Wi-Fi connection.
    try:
        active_backend = (
            backend if backend is not None else _backend.get_wifi_backend()()
        )
        connection = active_backend.get_connection()
    except Exception:
        # CoreWLAN unavailable (rare on a Mac) — fall to default.
        return scene_name, source, None
    if connection is None:
        # Step 5: no connection → home (default), no banner.
        return scene_name, source, None

    # Step 3: scenes.yaml lookup (gateway_mac still matches even when macOS
    # Location Services redacts connection.ssid to None).
    from .. import scenes_config
    registry = scenes_config.load_scenes_registry()
    gateway_mac = _gateway_mac_for_router_ip(
        getattr(connection, "router_ip", None),
    )
    hit = registry.lookup(ssid=connection.ssid, gateway_mac=gateway_mac)
    if hit is not None:
        match_key = (
            t("gateway MAC {mac}", mac=hit.gateway_mac) if hit.gateway_mac
            else f"\"{hit.ssid}\""
        )
        banner = t(
            "pinned scene: {scene} (matched {key} in scenes.yaml)",
            scene=t(hit.scene), key=match_key,
        )
        return hit.scene, _scene_mod.SOURCE_YAML, banner

    # Step 4: heuristic (WPA2/WPA3 Enterprise auth and BSSID count remain
    # available on Connection even when SSID is TCC-redacted).
    bssid_count = 0
    try:
        # get_scan_results returns the most recent scan from the
        # CoreWLAN cache without forcing a fresh probe (it's the
        # synchronous read of `wifi.cachedScanResults()` in macOS).
        bssid_count = len(active_backend.get_scan_results() or [])
    except Exception:
        bssid_count = 0
    inferred, reason = _scene_mod.classify_environment(
        connection.security, bssid_count, connection.ssid,
    )
    if not connection.ssid and inferred == _scene_mod.HOME:
        # Under TCC SSID redaction without positive enterprise/dense-AP
        # signals, fall cleanly to default `home` without a misleading banner.
        return scene_name, source, None
    banner = t(
        "auto-detected scene: {scene} ({reason})",
        scene=t(inferred), reason=reason,
    )
    return inferred, _scene_mod.SOURCE_AUTO, banner


def _resolve_dynamic_scene_for_connection(
    connection: object | None,
    *,
    visible_bssid_count: int = 0,
    current_scene: str | None = None,
    same_network: bool = False,
) -> tuple[str, str] | None:
    """Re-evaluate unpinned scene on Wi-Fi transitions (`scenes.yaml` > heuristic).

    Applies BSSID-density hysteresis (`>=30` to enter `office`, `<20` to leave
    `office`) when `same_network=True` on a non-Enterprise SSID so fluctuating
    neighbor scan counts do not flap scenes mid-session.
    """
    if connection is None:
        return None
    from .. import scene as _scene_mod
    from .. import scenes_config

    registry = scenes_config.load_scenes_registry()
    gateway_mac = _gateway_mac_for_router_ip(
        getattr(connection, "router_ip", None),
    )
    ssid = getattr(connection, "ssid", None)
    security = getattr(connection, "security", None)
    hit = registry.lookup(ssid=ssid, gateway_mac=gateway_mac)
    if hit is not None:
        return hit.scene, _scene_mod.SOURCE_YAML

    is_enterprise = bool(security and "enterprise" in str(security).lower())
    if (
        same_network
        and not is_enterprise
        and current_scene == _scene_mod.OFFICE
        and 20 <= visible_bssid_count < 30
    ):
        return _scene_mod.OFFICE, _scene_mod.SOURCE_AUTO

    inferred, _reason = _scene_mod.classify_environment(
        security, visible_bssid_count, ssid,
    )
    if not ssid and inferred == _scene_mod.HOME:
        return _scene_mod.HOME, _scene_mod.SOURCE_DEFAULT
    return inferred, _scene_mod.SOURCE_AUTO


def _emit_scene_banner(banner_text: str | None) -> None:
    """Print the resolution banner to stderr — unless suppressed.

    `DITING_SCENE_QUIET=1` silences the banner (for users / scripts
    that want clean startup). Source `cli` / `env` never produce a
    banner; this function is a no-op when `banner_text` is None.
    """
    if not banner_text:
        return
    if os.environ.get("DITING_SCENE_QUIET", "").strip():
        return
    print(banner_text, file=sys.stderr)


def _extract_scene_arg(argv: list[str]) -> str | None:
    """Pop ``--scene SCENE`` from ``argv`` in place.

    Returns the value, or ``None`` if the flag is absent (caller then
    falls back to ``DITING_SCENE`` env var, then to ``home`` default
    via :func:`diting.scene.resolve_scene`).

    Supports both ``--scene office`` and ``--scene=office`` forms.
    Invalid values trigger SystemExit so the caller does not have to
    repeat the validation.
    """
    from .. import scene as _scene_mod
    raw: str | None = None
    for i, arg in enumerate(argv):
        if arg == "--scene":
            if i + 1 >= len(argv):
                print(t(
                    "--scene requires a value ({names})",
                    names=" / ".join(_scene_mod.valid_scenes()),
                ), file=sys.stderr)
                sys.exit(2)
            raw = argv[i + 1]
            del argv[i:i + 2]
            break
        if arg.startswith("--scene="):
            raw = arg.split("=", 1)[1]
            del argv[i]
            break
    if raw is None:
        return None
    if raw not in _scene_mod.valid_scenes():
        print(t(
            "unsupported scene: {raw!r}; must be one of {names}",
            raw=raw, names=" / ".join(_scene_mod.valid_scenes()),
        ), file=sys.stderr)
        sys.exit(2)
    return raw


def _resolve_ble_presence_gate(
    cli_value: float | None,
    scene_default: float = 5.0,
) -> float:
    """Pick the active presence-gate seconds:
    CLI value > DITING_BLE_PRESENCE_GATE env var > scene_default.

    ``scene_default`` is the value from
    ``scene_defaults(active_scene)["ble_presence_gate_s"]`` — the CLI
    layer resolves the scene first and passes that value in. With
    the four canonical scenes that resolves to home=5.0, office=15.0,
    public=30.0, audit=0.0; an explicit ``--ble-presence-gate D``
    overrides whichever scene is active. The scene name itself is
    independent — used by session_meta and the LLM prompt — even
    when the gate value comes from a flag override.

    A blank env var is treated as absent so a parent shell can leave
    the scene default in place with ``DITING_BLE_PRESENCE_GATE= diting``.
    """
    if cli_value is not None:
        return cli_value
    from .. import analyze
    env = (os.environ.get("DITING_BLE_PRESENCE_GATE") or "").strip()
    if not env:
        return scene_default
    if env == "0":
        return 0.0
    try:
        return analyze.parse_since(env).total_seconds()
    except ValueError:
        # Env var with bad shape: warn once on stderr, fall back to
        # scene default rather than refusing to launch.
        print(t(
            "warning: DITING_BLE_PRESENCE_GATE={env!r} is not a "
            "valid duration; using scene default {default}s",
            env=env, default=scene_default,
        ), file=sys.stderr)
        return scene_default


def _resolve_lan_active_probe_with_warning(
    *,
    scene_default: bool,
) -> bool:
    """Resolve LAN active-probe flag at startup with stderr warning.

    Delegates the parse to ``lan_probes.resolve_lan_active_probe``;
    additionally prints a single stderr warning when
    ``DITING_LAN_PROBE`` is set to a non-empty value other than
    ``0`` or ``1``, then falls through to the scene default. Blank
    env var is treated as absent and is NOT a warning condition.
    """
    from .. import lan_probes as _lan_probes

    raw = os.environ.get("DITING_LAN_PROBE")
    if raw is not None:
        stripped = raw.strip()
        if stripped not in ("", "0", "1"):
            print(t(
                "warning: DITING_LAN_PROBE={raw!r} is not '0' or '1'; "
                "using scene default ({default})",
                raw=raw, default=t("on") if scene_default else t("off"),
            ), file=sys.stderr)
    return _lan_probes.resolve_lan_active_probe(
        scene_default=scene_default,
    )


def _extract_notify_arg(argv: list[str]) -> bool:
    """Pop ``--notify`` from ``argv`` in place; return True if present.

    Boolean flag; takes no value. Recognised on the default TUI
    subcommand (where this is called from main()) and on the
    ``monitor`` subcommand (parsed inside ``_run_monitor`` via the
    legacy ``"--notify" in args`` pattern, which keeps working
    because we only strip the flag from the default-subcommand
    path).
    """
    for i, arg in enumerate(argv):
        if arg == "--notify":
            del argv[i]
            return True
    return False


def _extract_no_companion_arg(argv: list[str]) -> bool:
    """Pop ``--no-companion`` from ``argv`` in place; return True if present.

    When present, disable companion forwarding for this process by setting
    ``DITING_COMPANION=0`` so :func:`companion.runtime.build_sink` returns
    None — the TUI / monitor runs normally but never offers events to the
    relay. For self-testing against a paired phone without push spam;
    pairing state on disk is untouched. Applies to both the default TUI
    subcommand and ``monitor`` (the env is read at sink-build time).
    """
    for i, arg in enumerate(argv):
        if arg == "--no-companion":
            del argv[i]
            os.environ["DITING_COMPANION"] = "0"
            return True
    return False


def _scan_interval() -> float:
    """Resolve scan interval from the DITING_SCAN_INTERVAL env var.

    Default is 7 s, which empirically sits above CoreWLAN's ~5 s
    throttle window — going below it just produces alternating empty
    scans (silent because of the panel's last-non-empty cache, but
    wasteful). Hard floor 3 s is the documented absolute minimum from
    the platform; smaller values are clamped.
    """
    import os
    raw = os.environ.get("DITING_SCAN_INTERVAL")
    if not raw:
        return 7.0
    try:
        return max(3.0, float(raw))
    except ValueError:
        return 7.0


