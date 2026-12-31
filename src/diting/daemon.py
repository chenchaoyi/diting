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
import fcntl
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
MENUBAR_LABEL = "dev.ccy.diting.menubar"
STATUS_INTERVAL_S = 5.0
TELEMETRY_INTERVAL_S = 300.0
LOG_ROTATION_CHECK_INTERVAL_S = 60.0
MAX_DAEMON_LOG_BYTES = 2 * 1024 * 1024

_MALLOC_DEBUG_ENV_KEYS: tuple[str, ...] = (
    "MallocStackLogging",
    "MallocStackLoggingNoCompact",
    "MallocStackLoggingDirectory",
)


def _scrub_malloc_env(env: dict[str, str] | None = None) -> None:
    target = os.environ if env is None else env
    for key in _MALLOC_DEBUG_ENV_KEYS:
        target.pop(key, None)

_HELD_FLOCK_FDS: dict[str, int] = {}


class DaemonError(Exception):
    """User-facing daemon management error."""


def daemon_lock_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else state_dir()
    return base / "daemon.lock"


def daemon_flock_path(root: Path | None = None) -> Path:
    base = Path(root) if root is not None else state_dir()
    return base / "daemon.flock"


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


def menubar_launch_agent_plist_path() -> Path:
    return launch_agents_dir() / f"{MENUBAR_LABEL}.plist"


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
    """Claim ``daemon.lock`` for the current process using both kernel
    ``fcntl.flock(LOCK_EX | LOCK_NB)`` and PID + ``lstart`` metadata, or raise
    :class:`DaemonError` if another live daemon already holds it."""
    base = Path(root) if root is not None else state_dir()
    ensure_private_dir(base, mode=0o700)
    key = str(base.resolve())
    flock_fd: int | None = None
    if key not in _HELD_FLOCK_FDS:
        fp = daemon_flock_path(base)
        flock_fd = os.open(str(fp), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            os.fchmod(flock_fd, 0o600)
        except OSError:
            pass
        locked = False
        last_exc: BlockingIOError | None = None
        for attempt in range(4):
            try:
                fcntl.flock(flock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except BlockingIOError as exc:
                last_exc = exc
                if attempt < 3:
                    time.sleep(0.005)
        if not locked:
            os.close(flock_fd)
            existing = read_daemon_lock(base)
            pid_hint = existing.get("pid") if isinstance(existing, dict) else None
            suffix = f" (pid {pid_hint})" if pid_hint else ""
            raise DaemonError(f"diting daemon is already running{suffix}") from last_exc

    running, existing = is_daemon_running(base, exclude_self=True)
    if running and existing is not None:
        if flock_fd is not None:
            try:
                fcntl.flock(flock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            os.close(flock_fd)
        raise DaemonError(
            f"diting daemon is already running (pid {existing.get('pid')})"
        )
    if flock_fd is not None:
        _HELD_FLOCK_FDS[key] = flock_fd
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
    """Remove ``daemon.lock`` (and release kernel ``flock``) if owned by ``expected_pid``."""
    base = Path(root) if root is not None else state_dir()
    owner = os.getpid() if expected_pid is None else expected_pid
    p = daemon_lock_path(base)
    lock = read_daemon_lock(base)
    if lock is not None and lock.get("pid") != owner:
        return
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass
    if owner == os.getpid():
        key = str(base.resolve())
        fd = _HELD_FLOCK_FDS.pop(key, None)
        if fd is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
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
    menubar_plist_installed = menubar_launch_agent_plist_path().is_file()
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
        "menubar_plist_installed": menubar_plist_installed,
        "plist_path": str(launch_agent_plist_path()),
        "menubar_plist_path": str(menubar_launch_agent_plist_path()),
        "status_path": str(p),
    }
    return out


def _resolve_stable_frozen_executable(exe: str) -> str:
    """Prefer the stable Homebrew prefix symlink (``/opt/homebrew/bin/diting``)
    over a versioned ``/Caskroom/diting/<ver>/...`` path so ``launchd`` plists
    remain valid after ``brew upgrade --cask diting``."""
    try:
        resolved = Path(exe).resolve().as_posix()
    except OSError:
        return exe
    if "/Caskroom/diting/" in resolved:
        prefix = resolved.split("/Caskroom/diting/", 1)[0]
        stable = Path(prefix) / "bin" / "diting"
        if stable.is_file() and os.access(stable, os.X_OK):
            return str(stable)
    return exe


def build_daemon_argv(
    *,
    scene: str | None = None,
    frozen: bool | None = None,
    executable: str | None = None,
) -> list[str]:
    """Build argv to invoke ``diting daemon run`` for both frozen and source installs."""
    is_frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    raw_exe = executable if executable is not None else sys.executable
    exe = _resolve_stable_frozen_executable(raw_exe) if is_frozen else raw_exe
    argv = (
        [exe, "daemon", "run"]
        if is_frozen
        else [exe, "-m", "diting", "daemon", "run"]
    )
    if scene:
        argv.extend(["--scene", scene])
    return argv


def _merged_daemon_path() -> str:
    """Guarantee user CLI dirs remain on PATH even when installed from GUI Menu Bar."""
    home_bin = str(Path.home() / ".local" / "bin")
    required = [
        home_bin,
        "/opt/homebrew/bin",
        "/usr/local/bin",
        "/usr/bin",
        "/bin",
        "/usr/sbin",
        "/sbin",
    ]
    seen: list[str] = []
    for entry in [*(os.environ.get("PATH") or "").split(":"), *required]:
        clean = entry.strip()
        if clean and clean not in seen:
            seen.append(clean)
    return ":".join(seen)


def _ensure_private_log_file(path: Path) -> None:
    """Ensure `path` exists with strict `0o600` permissions before `launchd`
    opens `StandardOutPath` / `StandardErrorPath`."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
    except OSError:
        pass


def _rotate_log_if_needed(path: Path, max_bytes: int = MAX_DAEMON_LOG_BYTES) -> None:
    """Enforce `0o600` on `path` and perform in-place copy-truncate rotation
    when `path` exceeds `max_bytes`.

    Copy-truncate preserves the active file inode so `launchd`'s open `O_APPEND`
    `fd 1`/`fd 2` continues writing cleanly from offset 0 instead of writing
    unbounded data into a renamed `.1` file.
    """
    try:
        if not path.is_file():
            return
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        if path.stat().st_size <= max_bytes:
            return
        prev = path.with_suffix(path.suffix + ".1")
        tmp_prev = path.with_suffix(path.suffix + ".1.tmp")
        dst_fd = os.open(
            str(tmp_prev),
            os.O_CREAT | os.O_WRONLY | os.O_TRUNC,
            0o600,
        )
        try:
            os.fchmod(dst_fd, 0o600)
        except OSError:
            pass
        with open(path, "rb") as src_f, os.fdopen(dst_fd, "wb") as dst_f:
            while True:
                chunk = src_f.read(65536)
                if not chunk:
                    break
                dst_f.write(chunk)
        os.replace(tmp_prev, prev)
        os.truncate(path, 0)
    except OSError:
        pass


def _resolve_menubar_bundle_and_exe() -> tuple[Path | None, str]:
    """Resolve the active `diting.app` bundle directory and its `diting-app`
    executable path for `dev.ccy.diting.menubar.plist`."""
    from . import _helper

    candidates: list[Path] = [
        Path("/Applications/diting.app"),
        Path.home() / "Applications" / "diting.app",
        Path.home() / "Library" / "Application Support" / "diting" / "diting.app",
    ]
    helper_bin = _helper.find_helper()
    if helper_bin:
        hp = Path(helper_bin)
        if hp.parent.name == "MacOS" and hp.parent.parent.name == "Contents":
            b = hp.parent.parent.parent
            if b not in candidates:
                candidates.append(b)
    for bundle in candidates:
        exe = bundle / "Contents" / "MacOS" / "diting-app"
        if exe.is_file() and os.access(exe, os.X_OK):
            return bundle, str(exe)
    default_bundle = (
        Path.home() / "Library" / "Application Support" / "diting" / "diting.app"
    )
    return None, str(default_bundle / "Contents" / "MacOS" / "diting-app")


def render_menubar_launchd_plist(
    *,
    root: Path | None = None,
    executable: str | None = None,
) -> bytes:
    """Serialize the Aqua user-login LaunchAgent plist for `diting.app --menubar`."""
    base = Path(root) if root is not None else state_dir()
    exe = executable if executable is not None else _resolve_menubar_bundle_and_exe()[1]
    env_vars: dict[str, str] = {
        "PATH": _merged_daemon_path(),
        "HOME": str(Path.home()),
    }
    if root is not None:
        env_vars["DITING_STATE_DIR"] = str(base)
    doc: dict[str, Any] = {
        "Label": MENUBAR_LABEL,
        "ProgramArguments": [exe, "--menubar"],
        "RunAtLoad": True,
        "KeepAlive": False,
        "ProcessType": "Interactive",
        "LimitLoadToSessionType": "Aqua",
        "AssociatedBundleIdentifiers": ["dev.ccy.diting.desktop"],
        "WorkingDirectory": str(Path.home()),
        "EnvironmentVariables": env_vars,
    }
    return plistlib.dumps(doc, fmt=plistlib.FMT_XML)


def _open_private_append(path: Path):
    _rotate_log_if_needed(path)
    fd = os.open(str(path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
    except OSError:
        pass
    return os.fdopen(fd, "ab")


def render_launchd_plist(
    *,
    scene: str | None = None,
    root: Path | None = None,
) -> bytes:
    """Serialize the user-level ``launchd`` plist XML for ``dev.ccy.diting.daemon``."""
    base = Path(root) if root is not None else state_dir()
    logs = daemon_logs_dir(base)
    env_vars: dict[str, str] = {
        "PATH": _merged_daemon_path(),
        "HOME": str(Path.home()),
    }
    if root is not None:
        env_vars["DITING_STATE_DIR"] = str(base)
    doc: dict[str, Any] = {
        "Label": DAEMON_LABEL,
        "ProgramArguments": build_daemon_argv(scene=scene),
        "RunAtLoad": True,
        "KeepAlive": True,
        "ProcessType": "Standard",
        "AssociatedBundleIdentifiers": ["dev.ccy.diting.desktop"],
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


_DEFAULT_RUN_LAUNCHCTL = _run_launchctl


def install_launch_agent(
    *,
    scene: str | None = None,
    root: Path | None = None,
    load_with_launchctl: bool = True,
    wait_s: float | None = None,
) -> dict[str, Any]:
    """Write ``dev.ccy.diting.daemon.plist`` and bootstrap it in ``launchd``."""
    base = Path(root) if root is not None else state_dir()
    ensure_private_dir(base, mode=0o700)
    logs_dir = daemon_logs_dir(base)
    ensure_private_dir(logs_dir, mode=0o700)
    _ensure_private_log_file(logs_dir / "daemon.out.log")
    _ensure_private_log_file(logs_dir / "daemon.err.log")
    _rotate_log_if_needed(logs_dir / "daemon.out.log")
    _rotate_log_if_needed(logs_dir / "daemon.err.log")
    plist_path = launch_agent_plist_path()
    menubar_plist_path = menubar_launch_agent_plist_path()
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(
        plist_path,
        render_launchd_plist(scene=scene, root=root).decode("utf-8"),
        mode=0o644,
    )
    atomic_write_text(
        menubar_plist_path,
        render_menubar_launchd_plist(root=root).decode("utf-8"),
        mode=0o644,
    )
    loaded = False
    detail = ""
    running = False
    pid: int | None = None
    if load_with_launchctl and sys.platform == "darwin":
        domain = _launchctl_domain()
        _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])
        # Stop any unmanaged detached daemon holding `daemon.lock` before
        # bootstrapping `KeepAlive: True` so `launchd` adopts cleanly without
        # entering a lock-contention respawn loop.
        stop_daemon(root=base, use_launchctl=False)
        rc, detail = _run_launchctl(["bootstrap", domain, str(plist_path)])
        loaded = rc == 0
        if loaded:
            effective_wait = (
                float(wait_s)
                if wait_s is not None
                else (12.0 if _run_launchctl is _DEFAULT_RUN_LAUNCHCTL else 0.05)
            )
            deadline = time.monotonic() + max(0.0, effective_wait)
            while time.monotonic() < deadline:
                running, lock = is_daemon_running(base, exclude_self=False)
                if running and lock is not None:
                    pid = lock.get("pid")
                    break
                time.sleep(0.05)
            if not running:
                running, lock = is_daemon_running(base, exclude_self=False)
                pid = lock.get("pid") if (running and lock) else None
        # Ensure `diting.app` Menu Bar is active in the current GUI session when
        # Auto-start is enabled (e.g. post-reboot upgrade), skipping when an
        # instance already holds `menubar.lock` or under mocked launchctl tests.
        if _run_launchctl is _DEFAULT_RUN_LAUNCHCTL:
            from .update import _is_menubar_lock_held

            bundle_dir, _ = _resolve_menubar_bundle_and_exe()
            if bundle_dir is not None and not _is_menubar_lock_held(base):
                try:
                    subprocess.run(
                        ["/usr/bin/open", "-g", str(bundle_dir)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=8.0,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
    return {
        "installed": True,
        "loaded": loaded,
        "running": running,
        "pid": pid,
        "plist_path": str(plist_path),
        "menubar_plist_path": str(menubar_plist_path),
        "detail": detail,
    }


def uninstall_launch_agent(
    *,
    root: Path | None = None,
    unload_with_launchctl: bool = True,
    stop_menubar: bool = False,
) -> dict[str, Any]:
    """Unload ``dev.ccy.diting.daemon`` from ``launchd``, stop any running
    daemon, and delete both daemon and Menu Bar login plists.

    By default `stop_menubar=False` so clicking `Auto-start: Off` inside the
    Menu Bar disables next-login launch without killing the live UI session.
    """
    plist_path = launch_agent_plist_path()
    menubar_plist_path = menubar_launch_agent_plist_path()
    if unload_with_launchctl and sys.platform == "darwin":
        domain = _launchctl_domain()
        _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])
        if stop_menubar:
            _run_launchctl(["bootout", f"{domain}/{MENUBAR_LABEL}"])
    stop_daemon(root=root, use_launchctl=False)
    existed = plist_path.is_file() or menubar_plist_path.is_file()
    for p in (plist_path, menubar_plist_path):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    return {
        "uninstalled": True,
        "had_plist": existed,
        "plist_path": str(plist_path),
        "menubar_plist_path": str(menubar_plist_path),
    }


def start_daemon(
    *,
    scene: str | None = None,
    root: Path | None = None,
    use_launchctl: bool = True,
    wait_s: float = 20.0,
) -> dict[str, Any]:
    """Start ``diting daemon`` via ``launchctl`` (if installed) or detached spawn."""
    base = Path(root) if root is not None else state_dir()
    running, lock = is_daemon_running(base, exclude_self=False)
    if running and lock is not None:
        return {"started": True, "already_running": True, "pid": lock.get("pid")}

    ensure_private_dir(base, mode=0o700)
    logs = daemon_logs_dir(base)
    ensure_private_dir(logs, mode=0o700)
    _rotate_log_if_needed(logs / "daemon.out.log")
    _rotate_log_if_needed(logs / "daemon.err.log")

    proc: subprocess.Popen[bytes] | None = None
    plist_path = launch_agent_plist_path()
    if use_launchctl and sys.platform == "darwin" and plist_path.is_file():
        needs_plist_refresh = False
        existing_scene: str | None = scene
        try:
            plist_doc = plistlib.loads(plist_path.read_bytes())
            if plist_doc.get("ProcessType") != "Standard":
                needs_plist_refresh = True
            if plist_doc.get("AssociatedBundleIdentifiers") != ["dev.ccy.diting.desktop"]:
                needs_plist_refresh = True
            prog_args = plist_doc.get("ProgramArguments")
            if isinstance(prog_args, list) and prog_args:
                prog0 = str(prog_args[0])
                if not Path(prog0).is_file() or "/Caskroom/diting/" in prog0:
                    needs_plist_refresh = True
                plist_scene: str | None = None
                if "--scene" in prog_args:
                    idx = prog_args.index("--scene")
                    if idx + 1 < len(prog_args):
                        plist_scene = str(prog_args[idx + 1])
                if existing_scene is None:
                    existing_scene = plist_scene
                elif existing_scene != plist_scene:
                    needs_plist_refresh = True
            else:
                needs_plist_refresh = True
        except Exception:
            needs_plist_refresh = True
        domain = _launchctl_domain()
        menubar_plist_path = menubar_launch_agent_plist_path()
        if not menubar_plist_path.is_file():
            try:
                atomic_write_text(
                    menubar_plist_path,
                    render_menubar_launchd_plist(root=root).decode("utf-8"),
                    mode=0o644,
                )
            except OSError:
                pass
        if needs_plist_refresh:
            atomic_write_text(
                plist_path,
                render_launchd_plist(scene=existing_scene, root=root).decode("utf-8"),
                mode=0o644,
            )
            _run_launchctl(["bootout", f"{domain}/{DAEMON_LABEL}"])
            _run_launchctl(["bootstrap", domain, str(plist_path)])
        else:
            rc, _ = _run_launchctl(["kickstart", "-k", f"{domain}/{DAEMON_LABEL}"])
            if rc != 0:
                _run_launchctl(["bootstrap", domain, str(plist_path)])
    else:
        argv = build_daemon_argv(scene=scene)
        env = dict(os.environ)
        _scrub_malloc_env(env)
        if root is not None:
            env["DITING_STATE_DIR"] = str(base)
        out_f = _open_private_append(logs / "daemon.out.log")
        err_f = _open_private_append(logs / "daemon.err.log")
        try:
            proc = subprocess.Popen(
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
        if proc is not None and proc.poll() is not None:
            # Detached child exited early — fail fast (<0.5s) instead of waiting 20s.
            break
        time.sleep(0.05)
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


def _tail_file_lines(path: Path, cap: int, max_window_bytes: int = 262144) -> list[str]:
    try:
        with path.open("rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            offset = max(0, size - max_window_bytes)
            f.seek(offset, os.SEEK_SET)
            chunk = f.read()
        lines = chunk.decode("utf-8", errors="replace").splitlines()
        if offset > 0 and lines:
            lines = lines[1:]
        return lines[-cap:]
    except OSError:
        return []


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
            result[key] = _tail_file_lines(p, cap)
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
    cli_scene: str | None = None,
    resolve_startup_scene: bool = False,
) -> None:
    """Run the foreground ``diting daemon`` loop (invoked by ``launchd`` or
    ``diting daemon run``).

    Acquires ``daemon.lock`` / ``daemon.flock`` and publishes an initial
    ``"warming_up": True`` ``daemon-status.json`` BEFORE importing heavy
    PyObjC/CoreWLAN/NaCl/OUI modules or probing helper subcommands so
    ``start_daemon``, ``install_launch_agent``, and Menu Bar ``kqueue``
    watchers observe daemon liveness immediately even on XProtect cold-starts.
    """
    base = Path(root) if root is not None else state_dir()
    active_scene = scene or "home"
    active_scene_source = scene_source
    active_ble_gate = ble_presence_gate_s
    active_lan_probe = lan_active_probe
    active_lan_upnp = lan_upnp_fetch
    lock_rec = acquire_daemon_lock(scene=active_scene, root=base)
    hostname = socket.gethostname()
    write_daemon_status(
        {
            "running": True,
            "warming_up": True,
            "link_state": "warming_up",
            "pid": lock_rec["pid"],
            "started_at": lock_rec["started_at"],
            "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
            "version": __version__,
            "hostname": hostname,
            "scene": active_scene,
        },
        root=base,
    )

    logger: Any = None
    engine: Any = None
    pub_task: asyncio.Task[None] | None = None

    try:
        from . import _helper
        from . import lan_probes as _lan_probes
        from . import scene as _scene_mod
        from .capture import ALL_SENSORS, CaptureEngine
        from .cli import _backend as _cli_backend
        from .cli import args as _cli_args
        from .companion.runtime import (
            DesktopStatusThrottle,
            _nudge_flush,
            build_desktop_status_payload,
        )
        from .event_log import EventLogger
        from .network import load_inventory
        from .weekly_report import WeeklySummaryCache

        status_throttle = DesktopStatusThrottle(steady_interval_s=TELEMETRY_INTERVAL_S)
        weekly_cache = WeeklySummaryCache(ttl_s=60.0)

        _scrub_malloc_env()

        def _write_live_status(*, running_flag: bool) -> dict[str, Any]:
            nonlocal active_scene
            snap = engine.snapshot_status() if engine is not None else {}
            live_scene = str(snap.get("scene") or active_scene)
            if live_scene != active_scene:
                active_scene = live_scene
                lock_rec["scene"] = active_scene
                try:
                    atomic_write_text(
                        daemon_lock_path(base),
                        json.dumps(lock_rec, ensure_ascii=False, indent=2) + "\n",
                        mode=0o600,
                    )
                except OSError:
                    pass
            weekly_summary: dict[str, Any] | None = None
            try:
                weekly_summary = weekly_cache.get(
                    logs_dirs=[daemon_logs_dir(base)],
                    active_scene=active_scene,
                    active_ssid=(
                        snap.get("ssid")
                        if isinstance(snap.get("ssid"), str)
                        else None
                    ),
                )
            except Exception:  # noqa: BLE001 — fail-soft
                weekly_summary = None
            doc: dict[str, Any] = {
                "running": running_flag,
                "warming_up": False,
                "pid": lock_rec["pid"] if running_flag else None,
                "started_at": lock_rec["started_at"],
                "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
                "version": __version__,
                "hostname": hostname,
                **snap,
                "scene": active_scene,
            }
            if weekly_summary is not None:
                doc["weekly_summary"] = weekly_summary
            write_daemon_status(doc, root=base)
            return doc

        logs = daemon_logs_dir(base)
        ensure_private_dir(logs, mode=0o700)
        _ensure_private_log_file(logs / "daemon.out.log")
        _ensure_private_log_file(logs / "daemon.err.log")
        _rotate_log_if_needed(logs / "daemon.out.log")
        _rotate_log_if_needed(logs / "daemon.err.log")

        # Reuse ONE Wi-Fi backend instance across startup scene resolution and
        # CaptureEngine so `diting.app --args connection` is never spawned twice.
        wifi_backend = (
            backend if backend is not None else _cli_backend.get_wifi_backend()()
        )
        if resolve_startup_scene:
            (
                active_scene,
                active_scene_source,
                _banner,
            ) = _cli_args._resolve_scene_at_startup(
                cli_scene,
                backend=wifi_backend,
            )
            defaults = _scene_mod.scene_defaults(active_scene)
            active_ble_gate = defaults.get("ble_presence_gate_s", 5.0)
            active_lan_probe = _cli_args._resolve_lan_active_probe_with_warning(
                scene_default=defaults.get("lan_active_probe", True),
            )
            active_lan_upnp = _lan_probes.resolve_upnp_fetch_enabled()
            if active_scene != lock_rec.get("scene"):
                lock_rec["scene"] = active_scene
                atomic_write_text(
                    daemon_lock_path(base),
                    json.dumps(lock_rec, ensure_ascii=False, indent=2) + "\n",
                    mode=0o600,
                )

        _scene_mod.set_scene(active_scene)

        helper_bin = _helper.find_helper()
        ble_bin = (
            helper_bin
            if helper_bin and _helper.has_ble_scan_subcommand(helper_bin)
            else None
        )
        inv = load_inventory()
        logger = EventLogger.to_path(
            logs / "daemon-events.jsonl",
            max_bytes=10 * 1024 * 1024,
        )
        status_wakeup = asyncio.Event()
        engine = CaptureEngine(
            wifi_backend,
            inv,
            logger=logger,
            sensors=ALL_SENSORS,
            scene_source=active_scene_source,
            ble_helper_path=ble_bin,
            ble_presence_gate_s=active_ble_gate,
            lan_active_probe=active_lan_probe,
            lan_upnp_fetch=active_lan_upnp,
            notify=True,
            on_status_change=status_wakeup.set,
            close_companion_on_teardown=False,
        )
        # Initialize `startup_conn` and `_companion_sink` BEFORE writing the
        # full live `daemon-status.json` so consumers transition directly from
        # `warming_up: True` to live association + companion truth.
        engine.prepare()

        async def _status_publisher() -> None:
            last_write_mono = 0.0
            last_log_rotate_mono = time.monotonic()
            while True:
                try:
                    status_wakeup.clear()
                    now_mono = time.monotonic()
                    if (now_mono - last_log_rotate_mono) >= LOG_ROTATION_CHECK_INTERVAL_S:
                        _rotate_log_if_needed(logs / "daemon.out.log")
                        _rotate_log_if_needed(logs / "daemon.err.log")
                        last_log_rotate_mono = now_mono
                    if await engine.reconcile_companion():
                        status_throttle.reset()
                    doc = _write_live_status(running_flag=True)
                    last_write_mono = time.monotonic()
                    sink = engine._companion_sink
                    if sink is not None:
                        payload = build_desktop_status_payload(
                            online=True,
                            link_state=str(doc.get("link_state") or "unknown"),
                            scene=active_scene,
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
                            weekly_summary=doc.get("weekly_summary"),
                        )
                        if status_throttle.should_emit(payload):
                            sink.offer_silent(payload)
                            _nudge_flush(sink)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 — keep status loop alive
                    print(f"diting daemon: status publisher warning: {exc}", file=sys.stderr)
                try:
                    await asyncio.wait_for(status_wakeup.wait(), timeout=STATUS_INTERVAL_S)
                    gap = 0.4 - (time.monotonic() - last_write_mono)
                    if gap > 0:
                        await asyncio.sleep(gap)
                except asyncio.TimeoutError:
                    pass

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
        if engine is not None:
            sink: Any = None
            try:
                from .companion.runtime import build_desktop_status_payload

                doc = _write_live_status(running_flag=False)
                sink = engine._companion_sink
                if sink is not None and not sink.is_unpaired():
                    offline_payload = build_desktop_status_payload(
                        online=False,
                        link_state=str(doc.get("link_state") or "unknown"),
                        scene=active_scene,
                        lan_count=int(doc.get("lan_count") or 0),
                        ble_count=int(doc.get("ble_count") or 0),
                        camera_enabled=bool(doc.get("camera_enabled", False)),
                        ssid=doc.get("ssid"),
                        bssid=doc.get("bssid"),
                        hostname=hostname,
                        daemon_active=False,
                        recent_outages=doc.get("recent_outages"),
                        weekly_summary=doc.get("weekly_summary"),
                    )
                    sink.offer_silent(offline_payload)
                    sink.flush(deadline_s=1.5)
            except Exception:
                pass
            finally:
                if sink is not None:
                    close = getattr(sink, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass
        else:
            try:
                write_daemon_status(
                    {
                        "running": False,
                        "warming_up": False,
                        "pid": None,
                        "started_at": lock_rec["started_at"],
                        "updated_at": datetime.now(timezone.utc).astimezone().isoformat(),
                        "version": __version__,
                        "hostname": hostname,
                        "scene": active_scene,
                    },
                    root=base,
                )
            except Exception:
                pass
        if logger is not None:
            try:
                logger.close()
            except Exception:
                pass
        release_daemon_lock(base, expected_pid=lock_rec["pid"])
