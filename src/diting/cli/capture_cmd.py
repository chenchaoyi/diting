"""Detached capture session management CLI subcommand (``diting capture``)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from ..i18n import t
from .registry import _emit_cli_error, _pop_arg_value, _render_help

# ---------- capture sessions ----------


def _pop_required_flag(
    rest: list[str],
    flag: str,
    *,
    action: str,
    json_mode: bool,
) -> str | None:
    present, val = _pop_arg_value(rest, flag)
    if present and (val is None or not val.strip()):
        _emit_cli_error(
            t("capture {action}: {flag} requires a value", action=action, flag=flag),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)
    return val


def _reject_unknown(rest: list[str], *, action: str, json_mode: bool) -> None:
    if rest:
        _emit_cli_error(
            t("capture {action}: unknown option {opt!r}", action=action, opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)


def _run_capture(argv: list[str]) -> None:
    """`diting capture {start|list|status|stop|tail}` — manage detached
    capture sessions backed by the CaptureEngine."""
    if not argv or argv[0] in ("-h", "--help"):
        print(_render_help("capture"), end="")
        return
    from ..sessions import SessionStore, SessionError

    action, rest = argv[0], list(argv[1:])
    store = SessionStore()
    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]

    if action == "start":
        name = _pop_required_flag(rest, "--name", action="start", json_mode=json_mode)
        sensors = _pop_required_flag(rest, "--sensors", action="start", json_mode=json_mode)
        out = _pop_required_flag(rest, "--out", action="start", json_mode=json_mode)
        duration = _pop_required_flag(rest, "--duration", action="start", json_mode=json_mode)
        _reject_unknown(rest, action="start", json_mode=json_mode)
        if not name:
            _emit_cli_error(
                t("capture start: --name is required"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            rec = store.start(
                name=name,
                sensors=sensors,
                out=out,
                duration=duration,
            )
        except SessionError as exc:
            _emit_cli_error(
                str(exc) if json_mode else t("capture: {msg}", msg=str(exc)),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        if json_mode:
            print(json.dumps(store.view(rec), ensure_ascii=False))
        else:
            print(t("started session {name} (pid {pid})",
                    name=rec["name"], pid=rec["pid"]))
            print(t("  capture: {path}", path=rec["capture_path"]))
        return

    if action == "list":
        _reject_unknown(rest, action="list", json_mode=json_mode)
        views = [store.view(r) for r in store.list_records()]
        if json_mode:
            print(json.dumps(views, ensure_ascii=False))
        elif not views:
            print(t("(no capture sessions)"))
        else:
            for v in views:
                print(f"  {v['name']:<16} {v['status']:<8} "
                      f"pid={v.get('pid')}  {v['capture_path']}")
        return

    if action == "status":
        name = _pop_required_flag(rest, "--name", action="status", json_mode=json_mode)
        if not name and len(rest) == 1 and not rest[0].startswith("-"):
            name = rest.pop(0)
        _reject_unknown(rest, action="status", json_mode=json_mode)
        if not name:
            _emit_cli_error(
                t("capture status: --name is required"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        rec = store.read_record(name)
        if rec is None:
            msg = f"no such session {name!r}"
            _emit_cli_error(
                msg if json_mode else t("capture: {msg}", msg=msg),
                json_mode=json_mode,
                code=1,
            )
            sys.exit(1)
        v = store.view(rec)
        if json_mode:
            print(json.dumps(v, ensure_ascii=False))
        else:
            for k in ("name", "status", "pid", "sensors",
                      "capture_path", "started_at", "duration"):
                print(f"  {k}: {v.get(k)}")
        return

    if action == "stop":
        stop_all = "--all" in rest
        rest = [a for a in rest if a != "--all"]
        name = _pop_required_flag(rest, "--name", action="stop", json_mode=json_mode)
        if not stop_all and not name and len(rest) == 1 and not rest[0].startswith("-"):
            name = rest.pop(0)
        _reject_unknown(rest, action="stop", json_mode=json_mode)
        if stop_all:
            stopped = store.stop_all()
            if json_mode:
                print(json.dumps(
                    [{"name": n, "status": s} for n, s in stopped],
                    ensure_ascii=False,
                ))
            elif not stopped:
                print(t("(nothing running to stop)"))
            else:
                for n, _s in stopped:
                    print(t("stopped {name}", name=n))
            return
        if not name:
            _emit_cli_error(
                t("capture stop: --name or --all is required"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            result = store.stop(name)
        except SessionError as exc:
            _emit_cli_error(
                str(exc) if json_mode else t("capture: {msg}", msg=str(exc)),
                json_mode=json_mode,
                code=1,
            )
            sys.exit(1)
        if json_mode:
            print(json.dumps({"name": name, "status": result}, ensure_ascii=False))
        else:
            print(t("session {name}: {status}", name=name, status=result))
        return

    if action == "tail":
        follow = ("-f" in rest) or ("--follow" in rest)
        rest = [a for a in rest if a not in ("-f", "--follow")]
        name = _pop_required_flag(rest, "--name", action="tail", json_mode=json_mode)
        nraw = _pop_required_flag(rest, "-n", action="tail", json_mode=json_mode)
        if nraw is None:
            nraw = _pop_required_flag(rest, "--lines", action="tail", json_mode=json_mode)
        if not name and len(rest) == 1 and not rest[0].startswith("-"):
            name = rest.pop(0)
        _reject_unknown(rest, action="tail", json_mode=json_mode)
        if not name:
            _emit_cli_error(
                t("capture tail: --name is required"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        n = 20
        if nraw is not None:
            try:
                n = int(nraw)
            except ValueError:
                _emit_cli_error(
                    t("capture tail: -n expects an integer"),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
        try:
            lines = store.tail_lines(name, n)
        except SessionError as exc:
            _emit_cli_error(
                str(exc) if json_mode else t("capture: {msg}", msg=str(exc)),
                json_mode=json_mode,
                code=1,
            )
            sys.exit(1)
        for ln in lines:
            print(ln)
        if follow:
            _follow_capture(store, name)
        return

    _emit_cli_error(
        t("capture: unknown action {action!r} "
          "(use start / list / status / stop / tail)", action=action),
        json_mode=json_mode,
        code=2,
    )
    sys.exit(2)



def _follow_capture(store, name: str) -> None:
    """Poll the session's capture file and print newly-appended lines until
    interrupted (the `-f` follow path)."""
    rec = store.read_record(name)
    if rec is None:
        return
    path = Path(rec["capture_path"])
    pos = path.stat().st_size if path.is_file() else 0
    try:
        while True:
            if path.is_file():
                size = path.stat().st_size
                if size > pos:
                    with path.open() as fh:
                        fh.seek(pos)
                        chunk = fh.read()
                        pos = fh.tell()
                    for ln in chunk.splitlines():
                        if ln.strip():
                            print(ln, flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass


