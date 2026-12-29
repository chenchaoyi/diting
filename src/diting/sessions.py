"""Managed capture sessions.

`SessionStore` owns the on-disk registry of named capture sessions: it
spawns a detached `diting stream` per session, records it, derives live
status from process liveness, stops sessions cleanly (SIGTERM), and tails
their capture files.

The registry lives under a STABLE state dir (``DITING_STATE_DIR`` else
``~/.diting``) — not the CWD like diting's other state files — so
``diting capture list`` finds sessions from any directory. Capture JSONL
holds real BSSIDs / MACs; living under ``~/.diting`` (outside any repo)
keeps it uncommitted.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import i18n
from .paths import atomic_write_text, ensure_private_dir

_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class SessionError(Exception):
    """A user-facing session error (bad name, duplicate, unknown)."""


def state_dir() -> Path:
    """The stable diting state root: ``DITING_STATE_DIR`` or ``~/.diting``."""
    override = os.environ.get("DITING_STATE_DIR")
    return Path(override).expanduser() if override else Path.home() / ".diting"


class SessionStore:
    def __init__(self, root: Path | None = None) -> None:
        self._root = Path(root) if root is not None else state_dir()

    # ---------- paths ----------

    @property
    def sessions_dir(self) -> Path:
        return self._root / "sessions"

    @property
    def captures_dir(self) -> Path:
        return self._root / "captures"

    def _record_path(self, name: str) -> Path:
        return self.sessions_dir / f"{name}.json"

    def _stderr_path(self, name: str) -> Path:
        return self.sessions_dir / f"{name}.stderr.log"

    def default_capture_path(self, name: str) -> Path:
        return self.captures_dir / f"{name}.jsonl"

    def _ensure_dirs(self) -> None:
        ensure_private_dir(self._root, mode=0o700)
        ensure_private_dir(self.sessions_dir, mode=0o700)
        ensure_private_dir(self.captures_dir, mode=0o700)

    # ---------- record CRUD ----------

    @staticmethod
    def _is_valid_name(name: str) -> bool:
        return bool(
            isinstance(name, str)
            and name
            and name not in (".", "..")
            and _NAME_RE.match(name)
        )

    @classmethod
    def validate_name(cls, name: str) -> None:
        if not cls._is_valid_name(name):
            raise SessionError(
                f"invalid session name {name!r}; use letters, digits, . _ -"
            )

    def write_record(self, rec: dict) -> None:
        name = rec.get("name")
        self.validate_name(name if isinstance(name, str) else "")
        self._ensure_dirs()
        atomic_write_text(
            self._record_path(rec["name"]),
            json.dumps(rec, ensure_ascii=False, indent=2),
            mode=0o600,
        )

    def read_record(self, name: str) -> dict | None:
        if not self._is_valid_name(name):
            return None
        p = self._record_path(name)
        if not p.is_file():
            return None
        try:
            return json.loads(p.read_text())
        except (json.JSONDecodeError, OSError):
            return None

    def delete_record(self, name: str) -> bool:
        if not self._is_valid_name(name):
            return False
        p = self._record_path(name)
        if p.is_file():
            p.unlink()
            return True
        return False

    def list_records(self) -> list[dict]:
        if not self.sessions_dir.is_dir():
            return []
        out: list[dict] = []
        for p in sorted(self.sessions_dir.glob("*.json")):
            try:
                out.append(json.loads(p.read_text()))
            except (json.JSONDecodeError, OSError):
                continue
        return out

    # ---------- liveness / status ----------

    @staticmethod
    def _pid_start_time(pid: int | None) -> str | None:
        """Query the OS process start timestamp via ``ps -o lstart= -p <pid>``.

        Used to verify PID identity across reboots or PID wraparound before
        treating a record as live or sending SIGTERM. Returns None when ``ps``
        is unavailable or the PID does not exist.
        """
        if not pid or pid <= 0:
            return None
        try:
            proc = subprocess.run(
                ["/bin/ps", "-o", "lstart=", "-p", str(pid)],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        if proc.returncode != 0:
            return None
        val = proc.stdout.strip()
        return val or None

    @staticmethod
    def _pid_is_zombie(pid: int | None) -> bool:
        """True when ``pid`` has already exited and is only awaiting parent reap."""
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return False
        try:
            proc = subprocess.run(
                ["/bin/ps", "-o", "stat=", "-p", str(pid)],
                capture_output=True,
                text=True,
                timeout=2.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if proc.returncode != 0:
            return False
        return proc.stdout.strip().startswith("Z")

    @staticmethod
    def pid_alive(pid: int | None) -> bool:
        if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True  # exists but not ours
        except OSError:
            return False
        return True

    def _pid_matches_record(self, rec: dict) -> bool:
        pid = rec.get("pid")
        if not self.pid_alive(pid):
            return False
        recorded_start = rec.get("pid_start_time")
        if recorded_start:
            current_start = self._pid_start_time(pid)
            if current_start is None or current_start != recorded_start:
                return False
        return True

    def live_status(self, rec: dict) -> str:
        """Derive status, never trusting a stale ``running``.

        A record whose status is a terminal value (``stopped`` / ``exited`` /
        ``crashed``) is returned as-is; a ``running`` record is verified
        against the pid (and its recorded start time when present) — alive
        and matching → ``running``, otherwise → ``exited``."""
        recorded = rec.get("status")
        if recorded in ("stopped", "exited", "crashed"):
            return recorded
        return "running" if self._pid_matches_record(rec) else "exited"

    def view(self, rec: dict) -> dict:
        v = dict(rec)
        v["status"] = self.live_status(rec)
        return v

    # ---------- lifecycle ----------

    def build_argv(self, *, capture_path: Path, sensors: str | None,
                   duration: str | None, scene: str | None = None) -> list[str]:
        # In a PyInstaller frozen install (`~/.local/bin/diting`, the shipped
        # binary) `sys.executable` IS the `diting` binary, which does not
        # understand `-m diting` — it parses `-m` as a subcommand and exits
        # with "unknown subcommand '-m'", so the detached stream prints --help
        # and dies instantly. Invoke its own `stream` verb directly. Only the
        # source / `uv run` install (where `sys.executable` is a real Python)
        # uses `-m diting`.
        if getattr(sys, "frozen", False):
            argv = [sys.executable]
        else:
            argv = [sys.executable, "-m", "diting"]
        if scene:
            argv += ["--scene", scene]
        argv += ["stream", "--out", str(capture_path)]
        if sensors:
            argv += ["--sensors", sensors]
        if duration:
            argv += ["--duration", duration]
        return argv

    def start(self, *, name: str, sensors: str | None = None,
              out: str | None = None, duration: str | None = None,
              scene: str | None = None, spawn=None) -> dict:
        """Spawn a detached capture and record it. ``spawn`` is an injection
        seam for tests: ``spawn(argv, stderr_path) -> pid``."""
        self.validate_name(name)
        existing = self.read_record(name)
        if existing is not None and self.live_status(existing) == "running":
            raise SessionError(
                f"session {name!r} is already running; stop it first"
            )
        self._ensure_dirs()
        capture_path = (
            Path(out).expanduser().resolve()
            if out
            else self.default_capture_path(name).resolve()
        )
        if capture_path.is_dir():
            raise SessionError(f"output path is a directory: {capture_path}")
        argv = self.build_argv(
            capture_path=capture_path,
            sensors=sensors,
            duration=duration,
            scene=scene,
        )
        stderr_path = self._stderr_path(name)
        pid = (spawn or self._spawn)(argv, stderr_path)
        pid_start = self._pid_start_time(pid)
        rec = {
            "name": name,
            "pid": pid,
            "sensors": sensors or "wifi,latency,rf",
            "capture_path": str(capture_path),
            "stderr_path": str(stderr_path),
            "started_at": datetime.now(timezone.utc).isoformat(),
            "duration": duration,
            "status": "running",
            "argv": argv,
        }
        if scene:
            rec["scene"] = scene
        if pid_start:
            rec["pid_start_time"] = pid_start
        self.write_record(rec)
        return rec

    @staticmethod
    def _spawn(argv: list[str], stderr_path: Path) -> int:
        # Detached: own process group (survives the parent's exit), no stdin,
        # JSONL goes to --out so stdout is discarded, stderr to a logfile.
        env = dict(os.environ)
        env["DITING_LANG"] = i18n.get_lang()
        with open(stderr_path, "ab") as errf:
            proc = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=errf,
                env=env,
                start_new_session=True,
            )
        return proc.pid

    def _wait_for_exit(self, rec: dict, pid: int, timeout: float) -> bool:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            if not self._pid_matches_record(rec) or self._pid_is_zombie(pid):
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.05)

    def stop(self, name: str, *, timeout: float = 3.0) -> str:
        """SIGTERM a running session, wait boundedly for exit (escalating to
        SIGKILL if needed), and mark it stopped; idempotent on a session that
        has already ended. Returns the resulting status."""
        rec = self.read_record(name)
        if rec is None:
            raise SessionError(f"no such session {name!r}")
        status = self.live_status(rec)
        if status != "running":
            return status  # already exited / stopped → nothing to do
        pid = rec.get("pid")
        if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError as exc:
                raise SessionError(
                    f"cannot stop session {name!r} (pid {pid}): permission denied"
                ) from exc
            except OSError as exc:
                raise SessionError(
                    f"cannot stop session {name!r} (pid {pid}): {exc}"
                ) from exc
            else:
                if not self._wait_for_exit(rec, pid, timeout):
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    except PermissionError as exc:
                        raise SessionError(
                            f"cannot kill session {name!r} (pid {pid}): permission denied"
                        ) from exc
                    except OSError as exc:
                        raise SessionError(
                            f"cannot kill session {name!r} (pid {pid}): {exc}"
                        ) from exc
                    else:
                        kill_wait = min(1.0, max(0.2, timeout))
                        if not self._wait_for_exit(rec, pid, kill_wait):
                            raise SessionError(
                                f"session {name!r} (pid {pid}) did not exit after SIGTERM/SIGKILL"
                            )
        rec["status"] = "stopped"
        self.write_record(rec)
        return "stopped"

    def stop_all(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for rec in self.list_records():
            if self.live_status(rec) == "running":
                out.append((rec["name"], self.stop(rec["name"])))
        return out

    # ---------- tail ----------

    def tail_lines(self, name: str, n: int = 20) -> list[str]:
        rec = self.read_record(name)
        if rec is None:
            raise SessionError(f"no such session {name!r}")
        path = Path(rec["capture_path"])
        if not path.is_file():
            return []
        if n <= 0:
            return []
        raw = path.read_bytes()
        lines = [
            ln for ln in raw.decode("utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        return lines[-n:]

    def tail_lines_with_cursor(
        self, name: str, n: int = 20
    ) -> tuple[list[str], int, int | None]:
        """Return ``(last_n_complete_lines, byte_offset, inode)`` from a single
        binary read so ``capture tail -f`` resumes without dropping lines."""
        rec = self.read_record(name)
        if rec is None:
            raise SessionError(f"no such session {name!r}")
        path = Path(rec["capture_path"])
        if not path.is_file():
            return [], 0, None
        with path.open("rb") as fh:
            st = os.fstat(fh.fileno())
            raw = fh.read()
        last_nl = raw.rfind(b"\n")
        if last_nl < 0:
            return [], 0, st.st_ino
        complete = raw[: last_nl + 1]
        pos = len(complete)
        if n <= 0:
            return [], pos, st.st_ino
        lines = [
            ln for ln in complete.decode("utf-8", errors="replace").splitlines()
            if ln.strip()
        ]
        return lines[-n:], pos, st.st_ino
