"""Top-level CLI entry point and registry-driven subcommand dispatcher."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Callable

from .. import i18n
from ..i18n import t
from . import (
    analyze_cmd as _analyze_cmd,
    args as _args,
    capture_cmd as _capture_cmd,
    checkup_cmd as _checkup_cmd,
    companion_cmd as _companion_cmd,
    registry as _registry,
    replay_cmd as _replay_cmd,
    sensors_cmd as _sensors_cmd,
    setup_cmd as _setup_cmd,
    troubleshoot_cmd as _troubleshoot_cmd,
)


def _resolve_scene_and_lan(
    scene_cli: str | None,
) -> tuple[str, str, float, bool, bool]:
    """Resolve startup scene, BLE gate default, and LAN probe knobs.

    Only called by commands that consume scene defaults (default TUI and
    ``stream``), keeping offline / one-shot commands free of CoreWLAN +
    ARP startup probes.
    """
    from .. import lan_probes as _lan_probes
    from .. import scene as _scene_mod

    scene_name, scene_source, scene_banner = _args._resolve_scene_at_startup(
        scene_cli,
    )
    _scene_mod.set_scene(scene_name)
    _args._emit_scene_banner(scene_banner)
    defaults = _scene_mod.scene_defaults(scene_name)
    scene_gate_default = defaults.get("ble_presence_gate_s", 5.0)
    scene_lan_probe_default = defaults.get("lan_active_probe", True)
    lan_active_probe = _args._resolve_lan_active_probe_with_warning(
        scene_default=scene_lan_probe_default,
    )
    lan_upnp_fetch = _lan_probes.resolve_upnp_fetch_enabled()
    return (
        scene_name,
        scene_source,
        scene_gate_default,
        lan_active_probe,
        lan_upnp_fetch,
    )


def _dispatch_status(rest: list[str], _scene_cli: str | None) -> None:
    _sensors_cmd._run_status(rest)


def _dispatch_scan(rest: list[str], _scene_cli: str | None) -> None:
    try:
        asyncio.run(_sensors_cmd._run_scan(rest))
    except KeyboardInterrupt:
        pass


def _dispatch_stream(rest: list[str], scene_cli: str | None) -> None:
    (
        _scene_name,
        scene_source,
        scene_gate_default,
        lan_active_probe,
        lan_upnp_fetch,
    ) = _resolve_scene_and_lan(scene_cli)
    try:
        asyncio.run(_sensors_cmd._run_stream(
            rest,
            scene_source=scene_source,
            ble_presence_gate_s=_args._resolve_ble_presence_gate(
                None, scene_default=scene_gate_default,
            ),
            lan_active_probe=lan_active_probe,
            lan_upnp_fetch=lan_upnp_fetch,
        ))
    except KeyboardInterrupt:
        pass


def _dispatch_calibrate(rest: list[str], _scene_cli: str | None) -> None:
    try:
        asyncio.run(_sensors_cmd._run_calibrate(rest))
    except KeyboardInterrupt:
        print(t("Calibration cancelled."))


def _dispatch_analyze(rest: list[str], _scene_cli: str | None) -> None:
    _analyze_cmd._run_analyze(rest)


def _dispatch_replay(rest: list[str], _scene_cli: str | None) -> None:
    _replay_cmd._run_replay(rest)


def _dispatch_troubleshoot(rest: list[str], _scene_cli: str | None) -> None:
    _troubleshoot_cmd._run_troubleshoot(rest)


def _dispatch_checkup(rest: list[str], _scene_cli: str | None) -> None:
    _checkup_cmd._run_checkup(rest)


def _dispatch_companion(rest: list[str], _scene_cli: str | None) -> None:
    _companion_cmd._run_companion(rest)


def _dispatch_capture(rest: list[str], _scene_cli: str | None) -> None:
    _capture_cmd._run_capture(rest)


def _dispatch_setup(rest: list[str], _scene_cli: str | None) -> None:
    _setup_cmd._run_setup(rest)


def _dispatch_update(rest: list[str], _scene_cli: str | None) -> None:
    _setup_cmd._run_update(rest)


def _dispatch_capabilities(rest: list[str], _scene_cli: str | None) -> None:
    _registry._run_capabilities(rest)


# Canonical verb -> handler table, kept 1:1 with registry._CANONICAL_VERBS.
_COMMAND_HANDLERS: dict[str, Callable[[list[str], str | None], None]] = {
    "status": _dispatch_status,
    "scan": _dispatch_scan,
    "stream": _dispatch_stream,
    "calibrate": _dispatch_calibrate,
    "analyze": _dispatch_analyze,
    "replay": _dispatch_replay,
    "troubleshoot": _dispatch_troubleshoot,
    "checkup": _dispatch_checkup,
    "companion": _dispatch_companion,
    "capture": _dispatch_capture,
    "setup": _dispatch_setup,
    "update": _dispatch_update,
    "capabilities": _dispatch_capabilities,
}


def main() -> None:
    """Top-level entry — a safety net so an agent (or a frozen binary)
    never sees a Python traceback.

    Deliberate `SystemExit` codes propagate unchanged (usage = 2,
    runtime = 1, ok = 0); `KeyboardInterrupt` exits 130 quietly; any
    other uncaught exception becomes a single `diting: <message>` line
    on stderr (or a JSON error object under `--json`) and exits 1.
    `DITING_DEBUG=1` re-raises so developers still get the traceback.
    """
    try:
        _dispatch()
    except SystemExit:
        raise
    except KeyboardInterrupt:
        sys.exit(130)
    except BaseException as exc:  # noqa: BLE001 — top-level safety net
        if os.environ.get("DITING_DEBUG"):
            raise
        msg = str(exc) or exc.__class__.__name__
        if "--json" in sys.argv:
            import json as _json
            print(_json.dumps({"error": msg, "code": 1}), file=sys.stderr)
        else:
            print(f"diting: {msg}", file=sys.stderr)
        sys.exit(1)


def _dispatch() -> None:
    args = sys.argv[1:]
    # --version short-circuits before any locale / log / scene / TUI work.
    if "--version" in args or "-V" in args:
        from .. import __version__
        print(f"diting {__version__}")
        return
    cli_lang = _args._extract_lang_arg(args)
    i18n.set_lang(i18n.resolve_lang(cli_lang))
    has_subcommand = any(a in _registry._KNOWN_SUBCOMMANDS for a in args)
    # Global `--log` belongs to the default TUI; leave subcommand `--log`
    # flags (e.g. `diting troubleshoot zoom --log cap.jsonl`) intact.
    cli_log = _args._extract_log_arg(args) if not has_subcommand else None
    log_path = _args._resolve_log_path(cli_log)
    tui_notify = _args._extract_notify_arg(args) if not has_subcommand else False
    ble_gate_cli = (
        _args._extract_ble_presence_gate_arg(args) if not has_subcommand else None
    )
    scene_cli = _args._extract_scene_arg(args)
    _args._extract_no_companion_arg(args)

    if not args:
        (
            scene_name,
            scene_source,
            scene_gate_default,
            lan_active_probe,
            lan_upnp_fetch,
        ) = _resolve_scene_and_lan(scene_cli)
        _setup_cmd._run_tui(
            log_path=log_path,
            notify=tui_notify,
            ble_presence_gate_s=_args._resolve_ble_presence_gate(
                ble_gate_cli, scene_default=scene_gate_default,
            ),
            scene=scene_name,
            scene_source=scene_source,
            lan_active_probe=lan_active_probe,
            lan_upnp_fetch=lan_upnp_fetch,
        )
        return

    cmd = args[0]
    if cmd in ("-h", "--help"):
        print(_registry._usage(), end="")
        return

    canonical = _registry._resolve_alias(cmd)
    if cmd in _registry._DEPRECATED_ALIASES:
        print(f"diting: {cmd!r} is deprecated; use {canonical!r}",
              file=sys.stderr)

    rest = args[1:]
    handler = _COMMAND_HANDLERS.get(canonical)
    if handler is not None:
        handler(rest, scene_cli)
        return

    print(t("diting: unknown subcommand {cmd!r}", cmd=cmd) + "\n",
          file=sys.stderr)
    print(_registry._usage(), end="", file=sys.stderr)
    sys.exit(2)
