"""User-level macOS ``launchd`` background sentinel (``diting daemon``).

Manages:
- ``~/Library/LaunchAgents/dev.ccy.diting.daemon.plist`` (overridable via
  ``DITING_LAUNCH_AGENTS_DIR`` for hermetic tests)
- PID + start-time verified lockfile ``~/.diting/daemon.lock`` (``0600``)
- Atomic ``0600`` status snapshot ``~/.diting/daemon-status.json`` read by
  ``diting.app`` Menu Bar and ``diting daemon status``
- Continuous headless sensing via :class:`CaptureEngine`, publishing periodic
  protocol-v4 ``desktop_status`` heartbeats to the paired mobile companion
"""

from __future__ import annotations

import asyncio
import json
import os
import plistlib
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .paths import atomic_write_text, ensure_private_dir
from .sessions import SessionStore, state_dir

DAEMON_LABEL = "dev.ccy.diting.daemon"
STATUS_INTERVAL_S = 5.0
TELEMETRY_INTERVAL_S = 30.0


class DaemonError(Exception):
    """User-facing daemon management error."""


def daemon_lock_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else state_dir()
    return base / "daemon.lock"


def daemon_status_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else state_dir()
    return base / "daemon-status.json"


def daemon_logs_dir(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else state_dir()
    return base / "logs"


def launch_agents_dir() -> Path:
    override = os.environ.get("DITING_LAUNCH_AGENTS_DIR")
    if override:
        return Path(override).expanduser()
    return Path.home() / "Library" / "LaunchAgents"


def launch_agent_plist_path() -> Path:
    return launch_agents_dir() / f"{DAEMON_LABEL}.plist"


def read_daemon_lock(root: Path | None = None) -> dict[str, Any] | None:
    p = daemon_lock_path(root)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _pid_alive(pid: int, expected_start: str | None) -> bool:
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if SessionStore._pid_is_zombie(pid):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    if expected_start:
        actual_start = SessionStore._pid_start_time(pid)
        if actual_start is not None and actual_start != expected_start:
            return False
    return True


def is_daemon_running(
    root: Path | None = None,
    *,
    exclude_self: bool = True,
) -> tuple[bool, dict[str, Any] | None]:
    """Return ``(True, lock_dict)`` iff a live ``diting daemon`` holds the lock."""
    lock = read_daemon_lock(root)
    if lock is None:
        return False, None
    pid = lock.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool):
        return False, None
    if exclude_self and pid == os.getpid():
        return False, None
    start_time = lock.get("pid_start_time")
    expected = start_time if isinstance(start_time, str) and start_time else None
    if not _pid_alive(pid, expected):
        return False, None
    return True, lock


def acquire_daemon_lock(
    *,
    scene: str = "home",
    root: Path | None = None,
) -> dict[str, Any]:
    """Claim ``daemon.lock`` for the current process, or raise :class:`DaemonError`
    if another live daemon already holds it."""
    base = Path(root) if root is not None else state_dir()
    ensure_private_dir(base, mode=0o700)
    running, existing = is_daemon_running(base, exclude_self=True)
    if running and existing is not None:
        raise DaemonError(
            f"diting daemon is already running (pid {existing.get('pid')})"
        )
    pid = os.getpid()
    record: dict[str, Any] = {
        "pid": pid,
        "pid_start_time": SessionStore._pid_start_time(pid),
        "started_at": datetime.now(timezone.utc).astimezone().isoformat(),
        "scene": scene,
        "version": __version__,
    }
    atomic_write_text(
        daemon_lock_path(base),
        json.dumps(record, ensure_ascii=False, indent=2) + "\n",
        mode=0o600,
    )
    return record


def release_daemon_lock(
    root: Path | None = None,
    *,
    expected_pid: int | None = None,
) -> None:
    """Remove ``daemon.lock`` if owned by ``expected_pid`` (defaults to self)."""
    owner = os.getpid() if expected_pid is None else expected_pid
    p = daemon_lock_path(root)
    lock = read_daemon_lock(root)
    if lock is not None and lock.get("pid") != owner:
        return
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass


def write_daemon_status(
    status: dict[str, Any],
    root: Path | None = None,
) -> None:
    """Atomically persist ``daemon-status.json`` with ``0600`` permissions."""
    base = Path(root) if root is not None else state_dir()
    ensure_private_dir(base, mode=0o700)
    atomic_write_text(
        daemon_status_path(base),
        json.dumps(status, ensure_ascii=False, indent=2) + "\n",
        mode=0o600,
    )


def read_daemon_status(root: Path | None = None) -> dict[str, Any]:
    """Read ``daemon-status.json`` and reconcile ``running`` against live PID
    verification so a crashed/killed daemon never reports stale ``running: true``."""
    base = Path(root) if root is not None else state_dir()
    running, lock = is_daemon_running(base, exclude_self=False)
    plist_installed = launch_agent_plist_path().is_file()
    p = daemon_status_path(base)
    stored: dict[str, Any] = {}
    if p.is_file():
        try:
            parsed = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                stored = parsed
        except (OSError, ValueError):
            stored = {}
    out: dict[str, Any] = {
        **stored,
        "running": running,
        "pid": lock.get("pid") if (running and lock) else None,
        "started_at": (
            lock.get("started_at")
            if (running and lock)
            else stored.get("started_at")
        ),
        "plist_installed": plist_installed,
        "plist_path": str(launch_agent_plist_path()),
        "status_path": str(p),
    }
    return out


def build_daemon_argv(
    *,
    scene: str | None = None,
    frozen: bool | None = None,
) -> list[str]:
    """Build argv to invoke ``diting daemon run`` for both frozen and source installs."""
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    argv = (
        [sys.executable, "daemon", "run"]
        if is_frozen
        else [sys.executable, "-m", "diting", "daemon", "run"]
    )
    if scene:
        argv.extend(["--scene", scene])
    return argv


def render_launchd_plist(
    *,
    scene: str | None = None,
    root: Path | None = None,
) -> bytes:
    """Serialize the user-level ``launchd`` plist XML for ``dev.ccy.diting.daemon``."""
    base = Path(root) if root is not None else state_dir()
    logs = daemon_logs_dir(base)
    env_vars: dict[str, str] = {
        "PATH": os.environ.get(
            "PATH",
            "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        ),
        "HOME": str(Path.home()),
    }
    if root is not None:
        env_vars["DITING_STATE_DIR"] = str(base)
    doc: dict[str, Any] = {
        "Label": DAEMON_LABEL,
        "ProgramArguments": build_daemon_argv(scene=scene),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Background",
        "WorkingDirectory": str(Path.home()),
        "StandardOutPath": str(logs / "daemon.out.log"),
        "StandardErrorPath": str(logs / "daemon.err.log"),
        "EnvironmentVariables": env_vars,
    }
    return plistlib.dumps(doc, fmt=plistlib.FMT_XML)


def _launchctl_domain() -> str:
    return f"gui/{os.getuid()}"


def _run_launchctl(args: list[str]) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            ["/bin/launchctl", *args],
            capture_output=True,
            text=True,
            timeout=8.0,
            check=False,
        )
        detail = (proc.stderr or proc.stdout or "").strip()
        return proc.returncode, detail
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, str(exc)


def install_launch_agent(
    *,
    scene: str | None = None,
    root: Path | None = None,
    load_with_launchctl: bool = True,
) -> dict[str, Any]:
    """Write ``dev.ccy.diting.daemon.plist`` and bootstrap it in ``launchd``."""
    base = Path(root) if root is not None else state_dir()
    ensure_private_dir(base, mode=0o700)
    ensure_private_dir(daemon_logs_dir(base), mode=0o700)
    plist_path = launch_agent_plist_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        plist_path,
        render_launchd_plist(scene=scene, root=root).decode("utf-8"),
        mode=0o644,
    )
    loaded = False
    detail = ""
    if load_with_launchctl and sys.platform == "darwin":
        domain = _launchctl_domain()
        _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])
        rc, detail = _run_launchctl(["bootstrap", domain, str(plist_path)])
        loaded = rc == 0
    return {
        "installed": True,
        "loaded": loaded,
        "plist_path": str(plist_path),
        "detail": detail,
    }


def uninstall_launch_agent(
    *,
    root: Path | None = None,
    unload_with_launchctl: bool = True,
) -> dict[str, Any]:
    """Unload ``dev.ccy.diting.daemon`` from ``launchd``, stop any running
    daemon, and delete the plist."""
    plist_path = launch_agent_plist_path()
    if unload_with_launchctl and sys.platform == "darwin":
        domain = _launchctl_domain()
        _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])
    stop_daemon(root=root, use_launchctl=False)
    existed = plist_path.is_file()
    try:
        plist_path.unlink(missing_ok=True)
    except OSError:
        pass
    return {
        "uninstalled": True,
        "had_plist": existed,
        "plist_path": str(plist_path),
    }


def start_daemon(
    *,
    scene: str | None = None,
    root: Path | None = None,
    use_launchctl: bool = True,
    wait_s: float = 2.0,
) -> dict[str, Any]:
    """Start ``diting daemon`` via ``launchctl`` (if installed) or detached spawn."""
    base = Path(root) if root is not None else state_dir()
    running, lock = is_daemon_running(base, exclude_self=False)
    if running and lock is not None:
        return {"started": True, "already_running": True, "pid": lock.get("pid")}

    ensure_private_dir(base, mode=0o700)
    logs = daemon_logs_dir(base)
    ensure_private_dir(logs, mode=0o700)

    plist_path = launch_agent_plist_path()
    if use_launchctl and sys.platform == "darwin" and plist_path.is_file():
        domain = _launchctl_domain()
        rc, _ = _run_launchctl(["kickstart", "-k", f"{domain}/{DAEMON_LABEL}"])
        if rc != 0:
            _run_launchctl(["bootstrap", domain, str(plist_path)])
    else:
        argv = build_daemon_argv(scene=scene)
        env = dict(os.environ)
        if root is not None:
            env["DITING_STATE_DIR"] = str(base)
        out_f = open(logs / "daemon.out.log", "ab")
        err_f = open(logs / "daemon.err.log", "ab")
        try:
            subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=out_f,
                stderr=err_f,
                start_new_session=True,
                env=env,
            )
        finally:
            out_f.close()
            err_f.close()

    deadline = time.monotonic() + max(0.0, wait_s)
    while time.monotonic() < deadline:
        running, lock = is_daemon_running(base, exclude_self=False)
        if running and lock is not None:
            return {"started": True, "already_running": False, "pid": lock.get("pid")}
        time.sleep(0.1)
    running, lock = is_daemon_running(base, exclude_self=False)
    return {
        "started": running,
        "already_running": False,
        "pid": lock.get("pid") if (running and lock) else None,
    }


def stop_daemon(
    *,
    root: Path | None = None,
    use_launchctl: bool = True,
    timeout_s: float = 5.0,
) -> dict[str, Any]:
    """Stop a running ``diting daemon`` cleanly via ``launchctl`` / ``SIGTERM``."""
    base = Path(root) if root is not None else state_dir()
    if use_launchctl and sys.platform == "darwin" and launch_agent_plist_path().is_file():
        domain = _launchctl_domain()
        _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])

    running, lock = is_daemon_running(base, exclude_self=False)
    if not running or lock is None:
        release_daemon_lock(base, expected_pid=lock.get("pid") if lock else None)
        return {"stopped": True, "was_running": False}

    pid = int(lock["pid"])
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    deadline = time.monotonic() + max(0.2, timeout_s)
    while time.monotonic() < deadline:
        still_alive, _ = is_daemon_running(base, exclude_self=False)
        if not still_alive:
            break
        time.sleep(0.1)
    still_alive, _ = is_daemon_running(base, exclude_self=False)
    if not still_alive:
        release_daemon_lock(base, expected_pid=pid)
    return {"stopped": not still_alive, "was_running": True, "pid": pid}


def tail_daemon_logs(
    *,
    lines: int = 50,
    root: Path | None = None,
) -> dict[str, Any]:
    base = Path(root) if root is not None else state_dir()
    logs = daemon_logs_dir(base)
    cap = max(1, min(1000, int(lines)))
    result: dict[str, list[str]] = {"stdout": [], "stderr": []}
    for key, fname in (("stdout", "daemon.out.log"), ("stderr", "daemon.err.log")):
        p = logs / fname
        if p.is_file():
            try:
                all_lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
                result[key] = all_lines[-cap:]
            except OSError:
                result[key] = []
    return {
        "logs_dir": str(logs),
        "stdout": result["stdout"],
        "stderr": result["stderr"],
    }


async def run_daemon_async(
    *,
    scene: str = "home",
    scene_source: str = "default",
    ble_presence_gate_s: float = 5.0,
    lan_active_probe: bool = True,
    lan_upnp_fetch: bool = True,
    duration_s: float | None = None,
    root: Path | None = None,
    backend: Any = None,
) -> None:
    """Run the foreground ``diting daemon`` loop (invoked by ``launchd`` or
    ``diting daemon run``)."""
    from . import _helper
    from . import scene as _scene_mod
    from .capture import ALL_SENSORS, CaptureEngine
    from .companion.runtime import build_desktop_status_payload
    from .event_log import EventLogger
    from .macos_backend import MacOSWiFiBackend
    from .network import load_inventory

    base = Path(root) if root is not None else state_dir()
    lock_rec = acquire_daemon_lock(scene=scene, root=base)
    logs = daemon_logs_dir(base)
    ensure_private_dir(logs, mode=0o700)
    _scene_mod.set_scene(scene)

    helper_bin = _helper.find_helper()
    ble_bin = (
        helper_bin
        if helper_bin and _helper.has_ble_scan_subcommand(helper_bin)
        else None
    )
    wifi_backend = backend if backend is not None else MacOSWiFiBackend()
    inv = load_inventory()
    logger = EventLogger.to_path(
        logs / "daemon-events.jsonl",
        max_bytes=10 * 1024 * 1024,
    )
    engine = CaptureEngine(
        wifi_backend,
        inv,
        logger=logger,
        sensors=ALL_SENSORS,
        scene_source=scene_source,
        ble_helper_path=ble_bin,
        ble_presence_gate_s=ble_presence_gate_s,
        lan_active_probe=lan_active_probe,
        lan_upnp_fetch=lan_upnp_fetch,
        notify=True,
    )

    hostname = socket.gethostname()

    def _write_live_status(*, running_flag: bool) -> dict[str, Any]:
        snap = engine.snapshot_status()
        doc: dict[str, Any] = {
            "running": running_flag,
            "pid": lock_rec["pid"] if running_flag else None,
            "started_at": lock_rec["started_at"],
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
            "version": __version__,
            "hostname": hostname,
            "scene": scene,
            **snap,
        }
        write_daemon_status(doc, root=base)
        return doc

    async def _status_publisher() -> None:
        # Yield briefly so `engine.run()` completes `engine._setup()` first,
        # populating `startup_conn` and `_companion_sink` immediately.
        await asyncio.sleep(0.2)
        last_telemetry_mono = 0.0
        while True:
            doc = _write_live_status(running_flag=True)
            now_mono = time.monotonic()
            sink = engine._companion_sink
            if sink is not None and (now_mono - last_telemetry_mono) >= TELEMETRY_INTERVAL_S:
                last_telemetry_mono = now_mono
                payload = build_desktop_status_payload(
                    online=True,
                    link_state=str(doc.get("link_state") or "unknown"),
                    scene=scene,
                    lan_count=int(doc.get("lan_count") or 0),
                    ble_count=int(doc.get("ble_count") or 0),
                    camera_enabled=bool(doc.get("camera_enabled", False)),
                    ssid=doc.get("ssid"),
                    bssid=doc.get("bssid"),
                    rssi_dbm=doc.get("rssi_dbm"),
                    gateway_rtt_ms=doc.get("gateway_rtt_ms"),
                    wan_rtt_ms=doc.get("wan_rtt_ms"),
                    wan_loss_pct=doc.get("wan_loss_pct"),
                    hostname=hostname,
                    daemon_active=True,
                    recent_outages=doc.get("recent_outages"),
                )
                sink.offer_silent(payload)
            await asyncio.sleep(STATUS_INTERVAL_S)

    loop = asyncio.get_running_loop()
    main_task = asyncio.current_task()

    def _on_term() -> None:
        if main_task is not None and not main_task.done():
            main_task.cancel()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _on_term)
        except (NotImplementedError, RuntimeError):
            pass

    pub_task: asyncio.Task[None] | None = None
    try:
        _write_live_status(running_flag=True)
        pub_task = asyncio.create_task(_status_publisher(), name="daemon-status-pub")
        await engine.run(duration_s=duration_s)
    except asyncio.CancelledError:
        pass
    finally:
        if pub_task is not None:
            pub_task.cancel()
            try:
                await pub_task
            except asyncio.CancelledError:
                pass
        try:
            logger.close()
        except Exception:
            pass
        try:
            _write_live_status(running_flag=False)
        except Exception:
            pass
        release_daemon_lock(base, expected_pid=lock_rec["pid"])
