"""Command-line entry point package.

Modularized into focused command modules loaded lazily on first use so
lightweight CLI invocations (``--version``, ``--help``, ``capabilities``,
``companion status``, ``status``) do not import ``zeroconf``, ``yaml``,
``rich``, ``asyncio``, or ``diting.analysis``.

The complete ``diting.cli`` surface remains re-exported via PEP 562
``__getattr__`` and monkeypatch-compatible via :class:`_CliPackage`:

- :mod:`diting.cli.registry` — declarative ``_COMMANDS`` metadata, help, capabilities
- :mod:`diting.cli.args` — global flag extractors & startup option resolvers
- :mod:`diting.cli.sensors_cmd` — ``status``, ``scan``, ``stream``, ``calibrate``
- :mod:`diting.cli.analyze_cmd` — ``analyze``
- :mod:`diting.cli.companion_cmd` — ``companion``
- :mod:`diting.cli.capture_cmd` — ``capture``
- :mod:`diting.cli.setup_cmd` — ``setup``, ``update``, helper readiness, TUI launch
- :mod:`diting.cli.main` — ``main()`` & registry-driven ``_dispatch()``
"""

from __future__ import annotations

import importlib as _importlib
import sys as _sys
import types as _types

from .main import main

# Lazy placeholder so `monkeypatch.setattr(cli, "MacOSWiFiBackend", ...)`
# works without eagerly importing `diting.macos_backend`.
MacOSWiFiBackend = None

# Ordered list of submodule names belonging to this package.
_SUBMODULE_NAMES = (
    "_backend",
    "registry",
    "args",
    "sensors_cmd",
    "analyze_cmd",
    "replay_cmd",
    "troubleshoot_cmd",
    "checkup_cmd",
    "outages_cmd",
    "history_cmd",
    "devices_cmd",
    "notify_cmd",
    "report_cmd",
    "companion_cmd",
    "daemon_cmd",
    "capture_cmd",
    "setup_cmd",
    "main",
)

# Public / internal symbol → owning submodule name for lazy PEP 562 lookup.
_ATTR_TO_SUBMODULE: dict[str, str] = {
    # analyze_cmd
    "_copy_to_clipboard": "analyze_cmd",
    "_run_analyze": "analyze_cmd",
    # args
    "_LOG_DEFAULT": "args",
    "_default_log_path": "args",
    "_emit_scene_banner": "args",
    "_extract_ble_presence_gate_arg": "args",
    "_extract_lang_arg": "args",
    "_extract_log_arg": "args",
    "_extract_no_companion_arg": "args",
    "_extract_notify_arg": "args",
    "_extract_scene_arg": "args",
    "_gateway_mac_for_router_ip": "args",
    "_resolve_ble_presence_gate": "args",
    "_resolve_lan_active_probe_with_warning": "args",
    "_resolve_log_path": "args",
    "_resolve_scene_at_startup": "args",
    "_scan_interval": "args",
    "_validate_lang": "args",
    # capture_cmd
    "_follow_capture": "capture_cmd",
    "_run_capture": "capture_cmd",
    # checkup_cmd
    "_run_checkup": "checkup_cmd",
    # outages_cmd
    "_run_outages": "outages_cmd",
    # history_cmd
    "_run_history": "history_cmd",
    # devices_cmd
    "_run_devices": "devices_cmd",
    # notify_cmd
    "_run_notify_cmd": "notify_cmd",
    # report_cmd
    "_run_report": "report_cmd",
    # companion_cmd
    "_companion_camera": "companion_cmd",
    "_companion_pair": "companion_cmd",
    "_companion_relay_url": "companion_cmd",
    "_companion_status": "companion_cmd",
    "_companion_unpair": "companion_cmd",
    "_run_companion": "companion_cmd",
    # daemon_cmd
    "_run_daemon_cmd": "daemon_cmd",
    # main
    "_COMMAND_HANDLERS": "main",
    "_dispatch": "main",
    # registry
    "_CANONICAL_VERBS": "registry",
    "_COMMANDS": "registry",
    "_DEPRECATED_ALIASES": "registry",
    "_KNOWN_SUBCOMMANDS": "registry",
    "_SILENT_ALIASES": "registry",
    "CAPABILITIES_SCHEMA_VERSION": "registry",
    "_arg_value": "registry",
    "_capabilities_manifest": "registry",
    "_command": "registry",
    "_denied_hint": "registry",
    "_fallback_hint": "registry",
    "_flag_usage": "registry",
    "_fmt": "registry",
    "_iso": "registry",
    "_parse_duration_seconds": "registry",
    "_render_help": "registry",
    "_resolve_alias": "registry",
    "_run_capabilities": "registry",
    "_usage": "registry",
    # replay_cmd
    "_run_replay": "replay_cmd",
    # troubleshoot_cmd
    "VALID_SCENARIOS": "troubleshoot_cmd",
    "_run_troubleshoot": "troubleshoot_cmd",
    "diagnose_from_connection": "troubleshoot_cmd",
    "diagnose_from_report": "troubleshoot_cmd",
    # sensors_cmd
    "_ble_device_to_dict": "sensors_cmd",
    "_collect_latest": "sensors_cmd",
    "_dataclass_snapshot_to_dict": "sensors_cmd",
    "_parse_sensors": "sensors_cmd",
    "_print_connection": "sensors_cmd",
    "_run_calibrate": "sensors_cmd",
    "_run_scan": "sensors_cmd",
    "_run_status": "sensors_cmd",
    "_run_stream": "sensors_cmd",
    "_scan_ble": "sensors_cmd",
    "_scan_lan": "sensors_cmd",
    "_scan_mdns": "sensors_cmd",
    "_scan_result_to_dict": "sensors_cmd",
    "_scan_wifi": "sensors_cmd",
    # setup_cmd
    "_PRECHECK_SETTLE": "setup_cmd",
    "_SETUP_LABELS": "setup_cmd",
    "_ensure_helper_ready": "setup_cmd",
    "_maybe_report_notifications": "setup_cmd",
    "_print_setup_human": "setup_cmd",
    "_route_denied_to_settings": "setup_cmd",
    "_run_setup": "setup_cmd",
    "_run_tui": "setup_cmd",
    "_run_update": "setup_cmd",
    "_setup_indent": "setup_cmd",
    "_setup_state_json": "setup_cmd",
    "_setup_word": "setup_cmd",
    "_sprint": "setup_cmd",
}

# Active overrides applied via `setattr(cli, name, value)` (e.g. pytest
# monkeypatch). Replayed onto any submodule loaded lazily afterward so
# cross-submodule patches work regardless of import order.
_OVERRIDES: dict[str, object] = {}


def _loaded_submodules() -> list[_types.ModuleType]:
    prefix = f"{__name__}."
    mods: list[_types.ModuleType] = []
    for sub in _SUBMODULE_NAMES:
        mod = _sys.modules.get(prefix + sub)
        if mod is not None:
            mods.append(mod)
    return mods


def _load_submodule(sub_name: str) -> _types.ModuleType:
    full_name = f"{__name__}.{sub_name}"
    already_loaded = full_name in _sys.modules
    mod = _importlib.import_module(full_name)
    if not already_loaded and _OVERRIDES:
        for attr, val in _OVERRIDES.items():
            if hasattr(mod, attr):
                setattr(mod, attr, val)
    return mod


def __getattr__(name: str) -> object:
    sub_name = _ATTR_TO_SUBMODULE.get(name)
    if sub_name is not None:
        mod = _load_submodule(sub_name)
        return getattr(mod, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


_INTERNAL_ATTRS = frozenset({
    "_OVERRIDES",
    "_SUBMODULE_NAMES",
    "_ATTR_TO_SUBMODULE",
    "_INTERNAL_ATTRS",
    "__class__",
})


class _CliPackage(_types.ModuleType):
    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        if name in _INTERNAL_ATTRS or name.startswith("__"):
            return
        if isinstance(value, _types.ModuleType):
            return
        # Ensure the owning submodule (if any) is loaded so patching an
        # attribute immediately propagates to it as well as any already-loaded
        # sibling submodules referencing the same name.
        owner = _ATTR_TO_SUBMODULE.get(name)
        if owner is not None:
            _load_submodule(owner)
        _OVERRIDES[name] = value
        for mod in _loaded_submodules():
            if hasattr(mod, name):
                setattr(mod, name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        _OVERRIDES.pop(name, None)


_sys.modules[__name__].__class__ = _CliPackage

__all__ = [
    "CAPABILITIES_SCHEMA_VERSION",
    "MacOSWiFiBackend",
    "VALID_SCENARIOS",
    "_CANONICAL_VERBS",
    "_COMMANDS",
    "_COMMAND_HANDLERS",
    "_DEPRECATED_ALIASES",
    "_KNOWN_SUBCOMMANDS",
    "_LOG_DEFAULT",
    "_PRECHECK_SETTLE",
    "_SETUP_LABELS",
    "_SILENT_ALIASES",
    "_arg_value",
    "_ble_device_to_dict",
    "_capabilities_manifest",
    "_collect_latest",
    "_command",
    "_companion_camera",
    "_companion_pair",
    "_companion_relay_url",
    "_companion_status",
    "_companion_unpair",
    "_copy_to_clipboard",
    "_dataclass_snapshot_to_dict",
    "_default_log_path",
    "_denied_hint",
    "_dispatch",
    "_emit_scene_banner",
    "_ensure_helper_ready",
    "_extract_ble_presence_gate_arg",
    "_extract_lang_arg",
    "_extract_log_arg",
    "_extract_no_companion_arg",
    "_extract_notify_arg",
    "_extract_scene_arg",
    "_fallback_hint",
    "_flag_usage",
    "_fmt",
    "_follow_capture",
    "_gateway_mac_for_router_ip",
    "_iso",
    "_maybe_report_notifications",
    "_parse_duration_seconds",
    "_parse_sensors",
    "_print_connection",
    "_print_setup_human",
    "_render_help",
    "_resolve_alias",
    "_resolve_ble_presence_gate",
    "_resolve_lan_active_probe_with_warning",
    "_resolve_log_path",
    "_resolve_scene_at_startup",
    "_route_denied_to_settings",
    "_run_analyze",
    "_run_calibrate",
    "_run_capabilities",
    "_run_capture",
    "_run_checkup",
    "_run_companion",
    "_run_replay",
    "_run_report",
    "_run_scan",
    "_run_setup",
    "_run_status",
    "_run_stream",
    "_run_troubleshoot",
    "_run_tui",
    "_run_update",
    "_scan_ble",
    "_scan_interval",
    "_scan_lan",
    "_scan_mdns",
    "_scan_result_to_dict",
    "_scan_wifi",
    "_setup_indent",
    "_setup_state_json",
    "_setup_word",
    "_sprint",
    "_usage",
    "_validate_lang",
    "diagnose_from_connection",
    "diagnose_from_report",
    "main",
]
