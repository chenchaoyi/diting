"""Detached capture session management CLI subcommand (``diting capture``)."""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from ..i18n import pad_cells, t
from .registry import _emit_cli_error, _parse_duration_seconds, _pop_arg_value, _render_help
from .sensors_cmd import _parse_sensors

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


def _run_capture(argv: list[str], *, scene: str | None = None) -> None:
    """`diting capture {start|list|status|stop|tail}` — manage detached
    capture sessions backed by the CaptureEngine."""
    if not argv or "-h" in argv or "--help" in argv:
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
        if sensors is not None:
            try:
                _parse_sensors(sensors, raise_on_error=True)
            except ValueError as exc:
                _emit_cli_error(
                    t("capture start: {msg}", msg=str(exc)),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
        if duration is not None:
            try:
                dur_s = _parse_duration_seconds(duration)
                if dur_s <= 0:
                    raise ValueError("duration must be positive")
            except ValueError as exc:
                _emit_cli_error(
                    t("capture start: invalid --duration: {msg}", msg=str(exc)),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
        if out is not None:
            out_path = Path(out).expanduser()
            if out_path.is_dir():
                _emit_cli_error(
                    t("capture start: output path is a directory: {path}", path=str(out_path)),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            out_parent = out_path.parent
            if not out_parent.is_dir():
                _emit_cli_error(
                    t("capture start: output directory does not exist: {path}", path=str(out_parent)),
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
                scene=scene,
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
                print(
                    f"  {pad_cells(str(v['name']), 16)} "
                    f"{pad_cells(str(v['status']), 8)} "
                    f"pid={v.get('pid')}  {v['capture_path']}"
                )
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
            if follow:
                lines, start_pos, start_inode = store.tail_lines_with_cursor(name, n)
            else:
                lines = store.tail_lines(name, n)
                start_pos, start_inode = None, None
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
            _follow_capture(
                store,
                name,
                start_pos=start_pos,
                start_inode=start_inode,
            )
        return

    _emit_cli_error(
        t("capture: unknown action {action!r} "
          "(use start / list / status / stop / tail)", action=action),
        json_mode=json_mode,
        code=2,
    )
    sys.exit(2)



def _follow_capture(
    store,
    name: str,
    *,
    start_pos: int | None = None,
    start_inode: int | None = None,
) -> None:
    """Poll the session's capture file and print newly-appended lines until
    interrupted (the `-f` follow path). Recovers cleanly across log rotation
    (truncation or inode replacement) and never splits multi-byte UTF-8."""
    rec = store.read_record(name)
    if rec is None:
        return
    path = Path(rec["capture_path"])
    if start_pos is not None:
        pos = start_pos
        inode: int | None = start_inode
    else:
        try:
            st0 = path.stat()
            pos = st0.st_size
            inode = st0.st_ino
        except OSError:
            pos = 0
            inode = None
    try:
        while True:
            try:
                st = path.stat()
            except OSError:
                time.sleep(0.5)
                continue
            if inode is not None and st.st_ino != inode:
                pos = 0
                inode = st.st_ino
            elif st.st_size < pos:
                pos = 0
            elif inode is None:
                inode = st.st_ino
            if st.st_size > pos:
                try:
                    with path.open("rb") as fh:
                        fh.seek(pos)
                        raw = fh.read()
                except OSError:
                    time.sleep(0.5)
                    continue
                last_nl = raw.rfind(b"\n")
                if last_nl >= 0:
                    complete = raw[: last_nl + 1]
                    pos += len(complete)
                    for ln in complete.decode("utf-8", errors="replace").splitlines():
                        if ln.strip():
                            print(ln, flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        sys.exit(130)


