"""Top-level CLI entry point and registry-driven subcommand dispatcher."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable

from .. import i18n
from ..i18n import t
from . import args as _args, registry as _registry


def _cmd_module(name: str):
    """Load a CLI command submodule through ``diting.cli`` so any active
    monkeypatch overrides on the package are applied before dispatch."""
    from . import _load_submodule
    return _load_submodule(name)


_LAZY_SUBMODULE_ALIASES = frozenset({
    "_analyze_cmd",
    "_capture_cmd",
    "_checkup_cmd",
    "_companion_cmd",
    "_devices_cmd",
    "_history_cmd",
    "_notify_cmd",
    "_replay_cmd",
    "_report_cmd",
    "_sensors_cmd",
    "_setup_cmd",
    "_troubleshoot_cmd",
})


def __getattr__(name: str):
    if name in _LAZY_SUBMODULE_ALIASES:
        return _cmd_module(name[1:])
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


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
    _cmd_module("sensors_cmd")._run_status(rest)


def _dispatch_scan(rest: list[str], _scene_cli: str | None) -> None:
    import asyncio
    asyncio.run(_cmd_module("sensors_cmd")._run_scan(rest))


def _dispatch_stream(
    rest: list[str],
    scene_cli: str | None,
    *,
    ble_gate_cli: float | None = None,
    notify_cli: bool = False,
) -> None:
    sensors_mod = _cmd_module("sensors_cmd")
    parsed = sensors_mod._parse_stream_args(rest, notify_default=notify_cli)
    if parsed is None:
        return
    import asyncio
    (
        _scene_name,
        scene_source,
        scene_gate_default,
        lan_active_probe,
        lan_upnp_fetch,
    ) = _resolve_scene_and_lan(scene_cli)
    asyncio.run(sensors_mod._run_stream(
        rest,
        scene_source=scene_source,
        ble_presence_gate_s=_args._resolve_ble_presence_gate(
            ble_gate_cli, scene_default=scene_gate_default,
        ),
        lan_active_probe=lan_active_probe,
        lan_upnp_fetch=lan_upnp_fetch,
        notify_default=notify_cli,
        _parsed=parsed,
    ))


def _dispatch_calibrate(rest: list[str], _scene_cli: str | None) -> None:
    import asyncio
    try:
        asyncio.run(_cmd_module("sensors_cmd")._run_calibrate(rest))
    except KeyboardInterrupt:
        print(t("Calibration cancelled."))
        sys.exit(130)


def _dispatch_analyze(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("analyze_cmd")._run_analyze(rest)


def _dispatch_replay(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("replay_cmd")._run_replay(rest)


def _dispatch_troubleshoot(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("troubleshoot_cmd")._run_troubleshoot(rest)


def _dispatch_checkup(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("checkup_cmd")._run_checkup(rest)


def _dispatch_outages(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("outages_cmd")._run_outages(rest)


def _dispatch_history(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("history_cmd")._run_history(rest)


def _dispatch_devices(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("devices_cmd")._run_devices(rest)


def _dispatch_notify(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("notify_cmd")._run_notify_cmd(rest)


def _dispatch_report(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("report_cmd")._run_report(rest)


def _dispatch_companion(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("companion_cmd")._run_companion(rest)


def _dispatch_daemon(rest: list[str], scene_cli: str | None) -> None:
    _cmd_module("daemon_cmd")._run_daemon_cmd(rest, scene=scene_cli)


def _dispatch_capture(rest: list[str], scene_cli: str | None) -> None:
    _cmd_module("capture_cmd")._run_capture(rest, scene=scene_cli)


def _dispatch_setup(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("setup_cmd")._run_setup(rest)


def _dispatch_update(rest: list[str], _scene_cli: str | None) -> None:
    _cmd_module("setup_cmd")._run_update(rest)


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
    "outages": _dispatch_outages,
    "history": _dispatch_history,
    "devices": _dispatch_devices,
    "notify": _dispatch_notify,
    "report": _dispatch_report,
    "companion": _dispatch_companion,
    "daemon": _dispatch_daemon,
    "capture": _dispatch_capture,
    "setup": _dispatch_setup,
    "update": _dispatch_update,
    "capabilities": _dispatch_capabilities,
}


def _scrub_malloc_stack_logging_env() -> None:
    """Strip inherited macOS MallocStackLogging debug vars so child `/sbin/ping`
    and frozen helper subprocesses never spam `daemon.err.log`."""
    for key in (
        "MallocStackLogging",
        "MallocStackLoggingNoCompact",
        "MallocStackLoggingDirectory",
    ):
        os.environ.pop(key, None)


def main() -> None:
    """Top-level entry — a safety net so an agent (or a frozen binary)
    never sees a Python traceback.

    Deliberate `SystemExit` codes propagate unchanged (usage = 2,
    runtime = 1, ok = 0); `KeyboardInterrupt` exits 130 quietly; any
    other uncaught exception becomes a single `diting: <message>` line
    on stderr (or a JSON error object under `--json`) and exits 1.
    `DITING_DEBUG=1` re-raises so developers still get the traceback.
    """
    _scrub_malloc_stack_logging_env()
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
    first_subcmd = next(
        (a for a in args if a in _registry._KNOWN_SUBCOMMANDS),
        None,
    )
    has_subcommand = first_subcmd is not None
    canonical_subcmd = (
        _registry._resolve_alias(first_subcmd) if first_subcmd is not None else None
    )
    # Global `--log` belongs to the default TUI; leave subcommand `--log`
    # flags (e.g. `diting troubleshoot zoom --log cap.jsonl`) intact.
    cli_log = _args._extract_log_arg(args) if not has_subcommand else None
    log_path = _args._resolve_log_path(cli_log)
    stream_or_tui = canonical_subcmd in (None, "stream")
    tui_notify = _args._extract_notify_arg(args) if stream_or_tui else False
    ble_gate_cli = (
        _args._extract_ble_presence_gate_arg(args) if stream_or_tui else None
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
        _cmd_module("setup_cmd")._run_tui(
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
    if canonical == "stream":
        _dispatch_stream(
            rest,
            scene_cli,
            ble_gate_cli=ble_gate_cli,
            notify_cli=tui_notify,
        )
        return
    handler = _COMMAND_HANDLERS.get(canonical)
    if handler is not None:
        handler(rest, scene_cli)
        return

    print(t("diting: unknown subcommand {cmd!r}", cmd=cmd) + "\n",
          file=sys.stderr)
    print(_registry._usage(), end="", file=sys.stderr)
    sys.exit(2)
