"""Command-line entry point package.

Modularized into focused command modules while keeping the complete
``diting.cli`` surface re-exported and monkeypatch-compatible:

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

import sys as _sys
import types as _types

from . import (
    _backend as _backend_mod,
    analyze_cmd as _analyze_cmd,
    args as _args,
    capture_cmd as _capture_cmd,
    checkup_cmd as _checkup_cmd,
    companion_cmd as _companion_cmd,
    main as _main,
    registry as _registry,
    replay_cmd as _replay_cmd,
    sensors_cmd as _sensors_cmd,
    setup_cmd as _setup_cmd,
    troubleshoot_cmd as _troubleshoot_cmd,
)
from .analyze_cmd import _copy_to_clipboard, _run_analyze
from .args import (
    _LOG_DEFAULT,
    _default_log_path,
    _emit_scene_banner,
    _extract_ble_presence_gate_arg,
    _extract_lang_arg,
    _extract_log_arg,
    _extract_no_companion_arg,
    _extract_notify_arg,
    _extract_scene_arg,
    _gateway_mac_for_router_ip,
    _resolve_ble_presence_gate,
    _resolve_lan_active_probe_with_warning,
    _resolve_log_path,
    _resolve_scene_at_startup,
    _scan_interval,
    _validate_lang,
)
from .capture_cmd import _follow_capture, _run_capture
from .checkup_cmd import _run_checkup
from .companion_cmd import (
    _companion_camera,
    _companion_pair,
    _companion_relay_url,
    _companion_status,
    _companion_unpair,
    _run_companion,
)
from .main import _COMMAND_HANDLERS, _dispatch, main
from .registry import (
    _CANONICAL_VERBS,
    _COMMANDS,
    _DEPRECATED_ALIASES,
    _KNOWN_SUBCOMMANDS,
    _SILENT_ALIASES,
    CAPABILITIES_SCHEMA_VERSION,
    _arg_value,
    _capabilities_manifest,
    _command,
    _denied_hint,
    _fallback_hint,
    _flag_usage,
    _fmt,
    _iso,
    _parse_duration_seconds,
    _render_help,
    _resolve_alias,
    _run_capabilities,
    _usage,
)
from .replay_cmd import _run_replay
from .troubleshoot_cmd import (
    VALID_SCENARIOS,
    _run_troubleshoot,
    diagnose_from_connection,
    diagnose_from_report,
)
from .sensors_cmd import (
    _ble_device_to_dict,
    _collect_latest,
    _dataclass_snapshot_to_dict,
    _parse_sensors,
    _print_connection,
    _run_calibrate,
    _run_scan,
    _run_status,
    _run_stream,
    _scan_ble,
    _scan_lan,
    _scan_mdns,
    _scan_result_to_dict,
    _scan_wifi,
)
from .setup_cmd import (
    _PRECHECK_SETTLE,
    _SETUP_LABELS,
    _ensure_helper_ready,
    _maybe_report_notifications,
    _print_setup_human,
    _route_denied_to_settings,
    _run_setup,
    _run_tui,
    _run_update,
    _setup_indent,
    _setup_state_json,
    _setup_word,
    _sprint,
)

# Lazy placeholder so `monkeypatch.setattr(cli, "MacOSWiFiBackend", ...)`
# works without eagerly importing `diting.macos_backend`.
MacOSWiFiBackend = None

_SUBMODULES = (
    _backend_mod,
    _registry,
    _args,
    _sensors_cmd,
    _analyze_cmd,
    _replay_cmd,
    _troubleshoot_cmd,
    _checkup_cmd,
    _companion_cmd,
    _capture_cmd,
    _setup_cmd,
    _main,
)


class _CliPackage(_types.ModuleType):
    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for mod in _SUBMODULES:
            if hasattr(mod, name):
                setattr(mod, name, value)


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
