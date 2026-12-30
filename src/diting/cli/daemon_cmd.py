"""``diting daemon`` CLI subcommand — manage the 24x7 background sentinel."""

from __future__ import annotations

import asyncio
import json
import sys

from .. import daemon as _daemon
from .. import scene as _scene
from ..i18n import t
from . import args as _args
from . import registry as _registry

_ACTIONS = (
    "status",
    "start",
    "stop",
    "restart",
    "install",
    "uninstall",
    "logs",
    "run",
)


def _run_daemon_cmd(args: list[str], *, scene: str | None = None) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("daemon"), end="")
        return

    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]

    lines_present, lines_raw = _registry._pop_arg_value(rest, "-n")
    tail_lines = 50
    if lines_present:
        try:
            tail_lines = int(lines_raw or "")
        except ValueError:
            tail_lines = -1
        if tail_lines <= 0:
            _registry._emit_cli_error(
                t("diting daemon: -n requires a positive integer"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    dur_present, dur_raw = _registry._pop_arg_value(rest, "--duration")
    duration_s: float | None = None
    if dur_present:
        if not dur_raw:
            _registry._emit_cli_error(
                t("diting daemon: --duration requires a value (e.g. 10s)"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            duration_s = float(dur_raw.rstrip("s"))
        except ValueError:
            _registry._emit_cli_error(
                t("diting daemon: invalid --duration {val!r}", val=dur_raw),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    action = rest.pop(0) if rest else "status"
    if action not in _ACTIONS or rest:
        bad = rest[0] if (action in _ACTIONS and rest) else action
        _registry._emit_cli_error(
            t("diting {cmd}: unknown action or option {opt!r}", cmd="daemon", opt=bad),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    if action == "status":
        st = _daemon.read_daemon_status()
        if json_mode:
            print(json.dumps(st, ensure_ascii=False))
            return
        state_word = t("running") if st.get("running") else t("stopped")
        pid_part = f" (pid {st['pid']})" if st.get("pid") else ""
        plist_word = t("installed") if st.get("plist_installed") else t("not installed")
        print(f"diting daemon: {state_word}{pid_part} · launchd: {plist_word}")
        if st.get("ssid"):
            print(
                f"  Wi-Fi: {st['ssid']}  ·  LAN: {st.get('lan_count', 0)}  ·  "
                f"BLE: {st.get('ble_count', 0)}"
            )
        return

    if action == "uninstall":
        res = _daemon.uninstall_launch_agent()
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            return
        print(t("Uninstalled launchd agent ({path})", path=res["plist_path"]))
        return

    if action == "stop":
        res = _daemon.stop_daemon()
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            sys.exit(0 if res.get("stopped") else 1)
        if not res.get("was_running"):
            print(t("diting daemon is not running."))
            return
        print(t("Stopped diting daemon."))
        return

    if action == "logs":
        res = _daemon.tail_daemon_logs(lines=tail_lines)
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            return
        for line in res["stderr"] + res["stdout"]:
            print(line)
        return

    resolved_scene, scene_source, _banner = _args._resolve_scene_at_startup(scene)

    if action == "install":
        res = _daemon.install_launch_agent(scene=resolved_scene)
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            return
        print(t("Installed launchd agent at {path}", path=res["plist_path"]))
        return

    if action == "start":
        res = _daemon.start_daemon(scene=resolved_scene)
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            sys.exit(0 if res.get("started") else 1)
        if res.get("already_running"):
            print(t("diting daemon is already running (pid {pid}).", pid=res.get("pid")))
            return
        if res.get("started"):
            print(t("Started diting daemon (pid {pid}).", pid=res.get("pid")))
            return
        print(t("diting daemon failed to start; check `diting daemon logs`."), file=sys.stderr)
        sys.exit(1)

    if action == "restart":
        _daemon.stop_daemon()
        res = _daemon.start_daemon(scene=resolved_scene)
        if json_mode:
            print(json.dumps(res, ensure_ascii=False))
            sys.exit(0 if res.get("started") else 1)
        if res.get("started"):
            print(t("Restarted diting daemon (pid {pid}).", pid=res.get("pid")))
            return
        print(t("diting daemon failed to restart."), file=sys.stderr)
        sys.exit(1)

    if action == "run":
        from .. import lan_probes as _lan_probes

        defaults = _scene.scene_defaults(resolved_scene)
        gate_default = defaults.get("ble_presence_gate_s", 5.0)
        lan_probe = _args._resolve_lan_active_probe_with_warning(
            scene_default=defaults.get("lan_active_probe", True),
        )
        lan_upnp = _lan_probes.resolve_upnp_fetch_enabled()
        try:
            asyncio.run(
                _daemon.run_daemon_async(
                    scene=resolved_scene,
                    scene_source=scene_source,
                    ble_presence_gate_s=gate_default,
                    lan_active_probe=lan_probe,
                    lan_upnp_fetch=lan_upnp,
                    duration_s=duration_s,
                )
            )
        except _daemon.DaemonError as exc:
            _registry._emit_cli_error(str(exc), json_mode=json_mode, code=1)
            sys.exit(1)
