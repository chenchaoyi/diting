"""Discover and call the diting-tianer Swift sidecar.

The helper is a tiny `.app` bundle (sources at <repo>/helper/) that owns
Location Services permission and, when invoked as a subprocess with
`scan`, prints one JSON document of unredacted scan results. When the
helper is missing or unreachable, callers fall back to direct CoreWLAN
(which still works for RSSI / channel but leaves SSID / BSSID
redacted on macOS 26 without permission).

Search order for the bundle:

1. ``DITING_HELPER`` env var — full path to either the bundle or
   the binary inside it
2. ``<repo>/helper/diting-tianer.app`` — picks up a developer build
   without copying anywhere (pinned first so contributors running
   ``uv run diting`` from a checkout always pick up their freshly-
   ``make helper``ed bundle, even if they also have the one-line
   installer's copy in place)
3. ``/Applications/diting-tianer.app``
4. ``~/Applications/diting-tianer.app``
5. ``~/Library/Application Support/diting/diting-tianer.app`` —
   where the curl-bash one-line installer drops the bundle
"""

from __future__ import annotations

import functools
import json
import os
import shutil
import signal
import struct
import subprocess
import sys
from datetime import datetime
from pathlib import Path

_ORIG_SUBPROCESS_RUN = subprocess.run

from . import i18n
from .backend import AssociateResult
from .models import ScanResult, normalize_bssid
from .sanitize import sanitize_text

# Mirrors CoreWLAN enum values; the helper passes the raw integers
# straight through so we can decode them once on this side.
_BAND = {0: None, 1: "2.4 GHz", 2: "5 GHz", 3: "6 GHz"}
_WIDTH_MHZ = {0: None, 1: 20, 2: 40, 3: 80, 4: 160}
_SECURITY = {
    -1: None,
    0: "Open",
    1: "WEP",
    2: "WPA Personal",
    3: "WPA Personal Mixed",
    4: "WPA2 Personal",
    5: "Personal",
    6: "Dynamic WEP",
    7: "WPA Enterprise",
    8: "WPA Enterprise Mixed",
    9: "WPA2 Enterprise",
    10: "Enterprise",
    11: "WPA3 Personal",
    12: "WPA3 Enterprise",
    13: "WPA3 Transition",
    14: "OWE",
    15: "OWE Transition",
}


def find_helper() -> str | None:
    """Return the path to a runnable diting.app (or legacy diting-tianer) binary."""
    override = os.environ.get("DITING_HELPER")
    if override:
        return _resolve(Path(override).expanduser())
    repo_helper_dir = Path(__file__).resolve().parents[2] / "helper"
    app_support_dir = Path("~/Library/Application Support/diting").expanduser()
    user_apps_dir = Path("~/Applications").expanduser()
    # At every tier, prefer the unified `diting.app` bundle before falling back
    # to legacy `diting-tianer.app` installations.
    candidates = [
        repo_helper_dir / "diting.app",
        repo_helper_dir / "diting-tianer.app",
        Path("/Applications/diting.app"),
        Path("/Applications/diting-tianer.app"),
        user_apps_dir / "diting.app",
        user_apps_dir / "diting-tianer.app",
        app_support_dir / "diting.app",
        app_support_dir / "diting-tianer.app",
    ]
    for c in candidates:
        resolved = _resolve(c)
        if resolved is not None:
            return resolved
    return None


def _resolve(path: Path) -> str | None:
    if path.is_file() and os.access(path, os.X_OK):
        return str(path)
    if path.suffix == ".app" and path.is_dir():
        for exe_name in ("diting-app", "diting-tianer"):
            binary = path / "Contents" / "MacOS" / exe_name
            if binary.is_file() and os.access(binary, os.X_OK):
                return str(binary)
    return None


_FAT_MAGIC = 0xCAFEBABE
_FAT_MAGIC_64 = 0xCAFEBABF
_CPU_TYPE_ARM64 = 0x0100000C


@functools.lru_cache(maxsize=1)
def _is_rosetta_on_arm64() -> bool:
    """True when this Python process runs under Rosetta 2 on Apple Silicon."""
    if sys.platform != "darwin":
        return False
    try:
        import ctypes

        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
        val = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(val))
        rc = libc.sysctlbyname(
            b"sysctl.proc_translated",
            ctypes.byref(val),
            ctypes.byref(size),
            None,
            0,
        )
        return rc == 0 and val.value == 1
    except (OSError, AttributeError):
        return False


@functools.lru_cache(maxsize=8)
def _is_universal_with_arm64_cached(binary: str, mtime_ns: int, size: int) -> bool:
    del mtime_ns, size  # cache invalidation keys only
    try:
        with open(binary, "rb") as fh:
            hdr = fh.read(8)
            if len(hdr) < 8:
                return False
            magic, nfat = struct.unpack(">II", hdr)
            if magic == _FAT_MAGIC:
                entry_size = 20
            elif magic == _FAT_MAGIC_64:
                entry_size = 32
            else:
                return False
            # Cap slice count to guard against corrupted headers.
            for _ in range(min(nfat, 16)):
                entry = fh.read(entry_size)
                if len(entry) < 4:
                    return False
                (cputype,) = struct.unpack(">I", entry[:4])
                if cputype == _CPU_TYPE_ARM64:
                    return True
            return False
    except OSError:
        return False


def _is_universal_with_arm64(binary: str) -> bool:
    """True iff ``binary`` is a Mach-O universal (fat) binary carrying an arm64 slice."""
    try:
        st = os.stat(binary)
    except OSError:
        return False
    return _is_universal_with_arm64_cached(binary, st.st_mtime_ns, st.st_size)


def _helper_argv(binary: str, *args: str) -> list[str]:
    """Build the argv for invoking the helper binary.

    When a Rosetta-translated Python process runs a universal2 ad-hoc-signed
    helper on Apple Silicon, macOS would otherwise pick the x86_64 slice whose
    ad-hoc CDHash differs from the arm64 slice launched via ``open``, causing
    ``locationd`` to invalidate Location authorization. Prefixing with
    ``/usr/bin/arch -arm64`` ensures the helper always runs natively.
    """
    if (
        _is_rosetta_on_arm64()
        and _is_universal_with_arm64(binary)
        and os.path.exists("/usr/bin/arch")
    ):
        return ["/usr/bin/arch", "-arm64", binary, *args]
    return [binary, *args]


def _run_helper_subprocess(
    argv: list[str],
    *,
    timeout: float,
    stdin_bytes: bytes | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[bytes]:
    """Run a helper command in its own POSIX process group so timeouts send
    SIGTERM -> grace -> SIGKILL to the full group (letting outer Swift
    wrappers trap SIGTERM and clean up `/usr/bin/open` + temp handoff files).

    When `subprocess.run` has been monkeypatched by unit tests, delegate to
    `subprocess.run` so existing boundary mocks work transparently.
    """
    if subprocess.run is not _ORIG_SUBPROCESS_RUN:
        kwargs: dict = {
            "capture_output": True,
            "timeout": timeout,
            "check": False,
        }
        if stdin_bytes is not None:
            kwargs["input"] = stdin_bytes
        if env is not None:
            kwargs["env"] = env
        return subprocess.run(argv, **kwargs)

    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if stdin_bytes is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )
    try:
        stdout_b, stderr_b = proc.communicate(input=stdin_bytes, timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            proc.terminate()
        try:
            proc.communicate(timeout=1.5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                proc.kill()
            try:
                proc.communicate(timeout=1.0)
            except Exception:  # noqa: BLE001
                pass
        raise
    return subprocess.CompletedProcess(
        argv,
        proc.returncode if proc.returncode is not None else 1,
        stdout_b or b"",
        stderr_b or b"",
    )


def scan_with_error(
    binary: str, timeout: float = 12.0
) -> tuple[list[ScanResult], dict, str | None]:
    """Run `<binary> scan` and decode the JSON payload, returning
    ``(results, iface_meta, error_message)``.

    ``error_message`` is None on success and a human-readable diagnostic
    string when the helper times out, fails to launch, exits non-zero, or
    emits malformed JSON.
    """
    try:
        proc = _run_helper_subprocess(
            _helper_argv(binary, "scan"),
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return [], {}, f"diting.app scan timed out after {timeout:.0f}s"
    except OSError as exc:
        return [], {}, f"failed to run diting.app scan: {exc}"
    if proc.returncode != 0:
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
        if proc.returncode == 3:
            detail = f": {stderr}" if stderr else ""
            return (
                [],
                {},
                f"Wi-Fi scan permission denied by macOS Location Services{detail} — run `diting setup`",
            )
        detail = f" ({stderr})" if stderr else ""
        return [], {}, f"diting.app scan exited with code {proc.returncode}{detail}"
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return [], {}, "diting.app scan returned malformed JSON"
    if not isinstance(payload, dict):
        return [], {}, "diting.app scan returned unexpected JSON payload"
    raw_err = payload.get("error")
    if isinstance(raw_err, str) and raw_err.strip():
        return [], {}, f"diting.app scan failed: {raw_err.strip()}"
    iface_meta = _normalize_iface_meta(payload.get("interface"))
    nets = payload.get("networks")
    if not isinstance(nets, list):
        nets = []
    ts = datetime.now().astimezone()
    out: list[ScanResult] = []
    for net in nets:
        if not isinstance(net, dict):
            continue
        bssid = net.get("bssid")
        if isinstance(bssid, str):
            bssid = normalize_bssid(bssid) or None
        else:
            bssid = None
        raw_ssid = net.get("ssid")
        clean_ssid = (
            (sanitize_text(raw_ssid) or None)
            if isinstance(raw_ssid, str) and raw_ssid
            else None
        )
        out.append(
            ScanResult(
                ssid=clean_ssid,
                bssid=bssid,
                rssi_dbm=_or_none_zero(net.get("rssi_dbm")),
                noise_dbm=_or_none_zero(net.get("noise_dbm")),
                channel=net.get("channel"),
                channel_width_mhz=_WIDTH_MHZ.get(net.get("channel_width_raw") or 0),
                channel_band=_BAND.get(net.get("channel_band_raw") or 0),
                phy_mode=None,   # CWNetwork does not expose activePHYMode
                security=_SECURITY.get(net.get("security_raw", -1)),
                timestamp=ts,
                country_code=net.get("country_code") or None,
                bss_load_pct=_safe_int(net.get("bss_load_pct")),
                bss_station_count=_safe_int(net.get("bss_station_count")),
                supports_802_11r=_safe_bool(net.get("supports_802_11r")),
                supports_802_11k=_safe_bool(net.get("supports_802_11k")),
                supports_802_11v=_safe_bool(net.get("supports_802_11v")),
            )
        )
    return _dedup_by_bssid(out), iface_meta, None


def _normalize_iface_meta(raw: object) -> dict:
    """Normalize the helper's `interface` metadata dict (ssid/bssid/channel/country)."""
    if not isinstance(raw, dict):
        return {}
    out = dict(raw)
    raw_ssid = out.get("ssid")
    if isinstance(raw_ssid, str) and raw_ssid:
        out["ssid"] = sanitize_text(raw_ssid) or None
    elif "ssid" in out:
        out["ssid"] = None
    raw_bssid = out.get("bssid")
    if isinstance(raw_bssid, str) and raw_bssid:
        out["bssid"] = normalize_bssid(raw_bssid) or None
    elif "bssid" in out:
        out["bssid"] = None
    ch = _safe_int(out.get("channel"))
    if ch is not None and ch > 0:
        out["channel"] = ch
    elif "channel" in out:
        out["channel"] = None
    return out


def connection_identity(binary: str, timeout: float = 6.0) -> dict:
    """Run `<binary> connection` and return normalized interface metadata.

    Lightweight alternative to `scan()` for one-shot `diting status` and
    initial connection polling when in-process CoreWLAN is TCC-redacted.
    Returns `{}` gracefully on older helpers (exit 64), timeout, or errors.
    """
    try:
        proc = _run_helper_subprocess(
            _helper_argv(binary, "connection"),
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, OSError):
        return {}
    if proc.returncode != 0:
        return {}
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {}
    if not isinstance(payload, dict) or payload.get("error"):
        return {}
    return _normalize_iface_meta(payload.get("interface"))


def scan(binary: str, timeout: float = 12.0) -> tuple[list[ScanResult], dict]:
    """Run `<binary> scan` and decode the JSON payload.

    Returns ([], {}) if the helper exits non-zero or its output is
    malformed; callers can then fall back to a direct CoreWLAN scan.
    The second element is the interface metadata dict (may contain
    'name', 'country_code', 'hardware_address') from helper schema v2;
    schema v1 returned a plain string and is treated as missing meta.
    """
    results, iface_meta, _err = scan_with_error(binary, timeout=timeout)
    return results, iface_meta


# camsnap exit codes mirror the repo-wide helper convention (0 ok, 3 TCC
# denied, 5 restricted). Exit 64 is the helper's "unknown subcommand" — an
# OLD bundle without the camsnap role — which we surface distinctly so the
# fix ("rebuild the helper") is obvious rather than looking like a TCC error.
# A one-shot camera grab; None frame + a status the caller can act on.
_CAMSNAP_STATUS_BY_EXIT = {
    0: "ok",
    3: "denied",
    4: "not_determined",
    5: "restricted",
    64: "unsupported",
}


def camsnap(
    binary: str,
    *,
    width: int | None = None,
    height: int | None = None,
    quality: float | None = None,
    timeout: float = 8.0,
) -> tuple[dict | None, str]:
    """Run `<binary> camsnap` and return one JPEG still frame.

    Returns ``(frame, status)`` where ``frame`` is
    ``{"fmt","w","h","b64"}`` on success (``status == "ok"``) or ``None``
    otherwise. ``status`` is "denied"/"restricted"/"not_determined" (TCC),
    "unsupported" (helper too old — no camsnap role, rebuild it), or "error"
    (timeout / bad output / other non-zero exit) so the session loop can stop
    on a hard failure but keep going on a transient.
    """
    args = _helper_argv(binary, "camsnap")
    if width is not None:
        args += ["--width", str(width)]
    if height is not None:
        args += ["--height", str(height)]
    if quality is not None:
        args += ["--quality", str(quality)]
    import os
    import signal

    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            start_new_session=True,
        )
    except OSError:
        return None, "error"
    try:
        stdout_bytes, _stderr_bytes = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except OSError:
            proc.terminate()
        try:
            proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except OSError:
                proc.kill()
            try:
                proc.communicate(timeout=1)
            except Exception:  # noqa: BLE001
                pass
        return None, "error"
    if proc.returncode != 0:
        return None, _CAMSNAP_STATUS_BY_EXIT.get(proc.returncode, "error")
    try:
        payload = json.loads(stdout_bytes)
    except json.JSONDecodeError:
        return None, "error"
    if not isinstance(payload, dict):
        return None, "error"
    b64 = payload.get("b64")
    w = payload.get("w")
    h = payload.get("h")
    if not isinstance(b64, str) or not b64 or not isinstance(w, int) or not isinstance(h, int):
        return None, "error"
    return {"fmt": "jpeg", "w": w, "h": h, "b64": b64}, "ok"


class CamStream:
    """A live camera stream from the helper's `camstream`: the camera stays
    open, so frames come smoothly without the per-frame cold-start + warm-up
    of `camsnap`. Iterate :meth:`frames`; call :meth:`close` to stop."""

    def __init__(self, proc) -> None:
        self._proc = proc
        self._closed = False
        self._iterating = False
        self.last_error: str | None = None

    def _capture_stderr_hint(self) -> None:
        if self.last_error:
            return
        stderr = getattr(self._proc, "stderr", None)
        read_fn = getattr(stderr, "read", None)
        if not callable(read_fn):
            return
        try:
            raw = read_fn()
        except (OSError, ValueError):
            return
        if isinstance(raw, bytes):
            text = raw.decode("utf-8", errors="replace").strip()
        elif isinstance(raw, str):
            text = raw.strip()
        else:
            text = ""
        if text:
            self.last_error = text.splitlines()[-1][:240]

    def frames(self):
        """Yield ``{"fmt","w","h","b64"}`` per streamed line until the helper
        exits or the stream is closed. Uses explicit ``readline()`` rather than
        ``TextIOWrapper.__next__`` so concurrent :meth:`close` can never raise
        ``ValueError: I/O operation on closed file``."""
        stdout = getattr(self._proc, "stdout", None)
        if stdout is None:
            return
        readline_fn = getattr(stdout, "readline", None)
        self._iterating = True
        try:
            if callable(readline_fn):
                while not self._closed:
                    try:
                        raw_line = readline_fn()
                    except (ValueError, OSError):
                        if self._closed:
                            return
                        raise
                    if not raw_line or self._closed:
                        break
                    if isinstance(raw_line, bytes):
                        line = raw_line.decode("utf-8", errors="replace").strip()
                    else:
                        line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(d, dict):
                        continue
                    err = d.get("error")
                    if isinstance(err, str) and err and not self._closed:
                        self.last_error = err
                        raise RuntimeError(f"camstream error: {err}")
                    b64, w, h = d.get("b64"), d.get("w"), d.get("h")
                    if isinstance(b64, str) and b64 and isinstance(w, int) and isinstance(h, int):
                        yield {"fmt": "jpeg", "w": w, "h": h, "b64": b64}
            else:
                for raw_line in stdout:
                    if self._closed:
                        break
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        d = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(d, dict):
                        continue
                    err = d.get("error")
                    if isinstance(err, str) and err and not self._closed:
                        self.last_error = err
                        raise RuntimeError(f"camstream error: {err}")
                    b64, w, h = d.get("b64"), d.get("w"), d.get("h")
                    if isinstance(b64, str) and b64 and isinstance(w, int) and isinstance(h, int):
                        yield {"fmt": "jpeg", "w": w, "h": h, "b64": b64}
        except (ValueError, OSError):
            if self._closed:
                return
            raise
        finally:
            self._iterating = False
            if self._closed:
                for pipe_name in ("stdout", "stderr"):
                    pipe = getattr(self._proc, pipe_name, None)
                    close_fn = getattr(pipe, "close", None)
                    if callable(close_fn):
                        try:
                            close_fn()
                        except (OSError, ValueError):
                            pass
        if not self._closed:
            poll_fn = getattr(self._proc, "poll", None)
            if callable(poll_fn):
                rc = poll_fn()
                if rc is None:
                    try:
                        rc = self._proc.wait(timeout=0.5)
                    except (subprocess.TimeoutExpired, OSError, ValueError):
                        rc = None
                if rc is not None:
                    self._capture_stderr_hint()
                    raise RuntimeError(f"camstream exited unexpectedly (rc={rc})")

    def close(self) -> None:
        import os
        import signal

        self._closed = True

        pid = getattr(self._proc, "pid", None)
        pgid: int | None = None
        if isinstance(pid, int) and pid > 0 and hasattr(os, "killpg"):
            try:
                cand_pgid = os.getpgid(pid)
                if cand_pgid != os.getpgrp():
                    pgid = cand_pgid
            except OSError:
                pgid = None

        try:
            if pgid is not None:
                os.killpg(pgid, signal.SIGTERM)
            else:
                self._proc.terminate()
            self._proc.wait(timeout=2)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            try:
                if pgid is not None:
                    os.killpg(pgid, signal.SIGKILL)
                else:
                    self._proc.kill()
            except OSError:
                pass
            try:
                self._proc.wait(timeout=1)
            except (subprocess.TimeoutExpired, OSError, ValueError):
                pass
        finally:
            if not self._iterating:
                for pipe_name in ("stdout", "stderr"):
                    pipe = getattr(self._proc, pipe_name, None)
                    close_fn = getattr(pipe, "close", None)
                    if callable(close_fn):
                        try:
                            close_fn()
                        except (OSError, ValueError):
                            pass


def camstream(
    binary: str,
    *,
    interval: float | None = None,
    width: int | None = None,
    height: int | None = None,
    quality: float | None = None,
) -> CamStream:
    """Start the helper's continuous camera stream and return a
    :class:`CamStream`."""
    args = _helper_argv(binary, "camstream")
    if interval is not None:
        args += ["--interval", str(interval)]
    if width is not None:
        args += ["--width", str(width)]
    if height is not None:
        args += ["--height", str(height)]
    if quality is not None:
        args += ["--quality", str(quality)]
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        start_new_session=True,
    )
    return CamStream(proc)


def _dedup_by_bssid(rows: list[ScanResult]) -> list[ScanResult]:
    # CoreWLAN's scanForNetworksWithName_error_ can return multiple
    # instances of the same BSSID per call (each scan dwell on a
    # different channel sees the beacon and produces a separate
    # CWNetwork). The visible artefact is a Wi-Fi table with the same
    # row repeated 2-4 times. Collapse to one row per BSSID, keep the
    # strongest RSSI; preserve first-seen order across distinct BSSIDs.
    # Rows with bssid=None (TCC-redacted path) bypass dedup — every
    # such row is its own anonymous scan result.
    seen_idx: dict[str, int] = {}
    out: list[ScanResult] = []
    for r in rows:
        if r.bssid is None:
            out.append(r)
            continue
        idx = seen_idx.get(r.bssid)
        if idx is None:
            seen_idx[r.bssid] = len(out)
            out.append(r)
            continue
        prev = out[idx]
        prev_rssi = prev.rssi_dbm if prev.rssi_dbm is not None else -200
        new_rssi = r.rssi_dbm if r.rssi_dbm is not None else -200
        if new_rssi > prev_rssi:
            # Replace in-place at the prev position to keep order stable.
            out[idx] = r
    return out


def _safe_int(value) -> int | None:
    """Pass through int values that fit a signed range, otherwise None.

    Defensive against malformed helper output (string instead of int,
    float, None) — we never want a typed Python field to surface a
    value the dataclass slot rejects with a downstream TypeError.
    """
    if isinstance(value, bool):
        # bool is a subclass of int; explicit check keeps a stray
        # `true` from being passed through as 1.
        return None
    if isinstance(value, int):
        return value
    return None


def _safe_bool(value) -> bool | None:
    """Boolean-or-None coercion. Anything other than a true bool
    (including 1, 0, "yes", None) becomes None so callers can rely on
    the field being a clean three-state."""
    if isinstance(value, bool):
        return value
    return None


def _or_none_zero(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        v = int(value)
    except (TypeError, ValueError):
        return None
    return v if v != 0 else None


# ---------- one-shot setup helpers ----------

def has_permission(binary: str) -> bool:
    """Quick liveness check: did the helper return at least one BSSID?

    A redacted scan returns networks with all BSSIDs as None. Seeing
    even one populated BSSID proves Location Services is granted to
    the helper bundle.
    """
    try:
        proc = subprocess.run(
            _helper_argv(binary, "scan"), capture_output=True, timeout=12, check=False
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    if proc.returncode != 0:
        return False
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    nets = data.get("networks")
    if not isinstance(nets, list):
        return False
    return any(isinstance(net, dict) and net.get("bssid") for net in nets)


def has_bluetooth_permission(binary: str) -> bool:
    """Probe whether ``binary`` has Bluetooth TCC granted.

    Runs the helper's ``bluetooth-status`` subcommand, which exits 0
    only when ``CBCentralManager.state`` resolves to ``.poweredOn``.
    Every other outcome (``.unauthorized`` / ``.poweredOff`` /
    ``.unsupported`` / 2 s timeout / SIGABRT-on-TCC-violation) becomes
    a non-zero exit and we report False — the launcher then prompts
    the user via the GUI helper bundle.

    The timeout is 8 s here (the helper itself caps at 2 s on the
    state wait, plus disclaim re-spawn / process boot overhead).
    """
    try:
        proc = subprocess.run(
            _helper_argv(binary, "bluetooth-status"),
            capture_output=True, timeout=8, check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


# Read-only auth-probe exit code → status string. Lets `diting setup`
# distinguish a pending grant (`not_determined`) from a settled denial.
_AUTH_STATUS_BY_EXIT = {
    0: "authorized",
    3: "denied",
    4: "not_determined",
    5: "restricted",
}


def _auth_status(binary: str, subcommand: str, *, env: dict | None = None,
                 timeout: float = 6.0) -> str:
    try:
        proc = subprocess.run(
            _helper_argv(binary, subcommand), capture_output=True, timeout=timeout,
            check=False, env=env,
        )
    except (subprocess.TimeoutExpired, OSError):
        return "unknown"
    return _AUTH_STATUS_BY_EXIT.get(proc.returncode, "unknown")


def location_status(binary: str, *, settle: float | None = None) -> str:
    """Read-only Location TCC status via `location-status` (no prompt, no
    scan): one of authorized / denied / not_determined / restricted /
    unknown.

    `settle` overrides the helper's registration-settle bound (seconds) via
    `DITING_LOC_SETTLE`. A freshly-created CLLocationManager reports
    notDetermined until it registers with the location daemon; the helper
    waits up to `settle` for the delegate callback before reading the
    property. `setup`'s prompt-launch pre-check passes a short value so a
    not-yet-granted system is reported quickly; leave None for the accurate
    4 s default used by `--json` / non-interactive reads."""
    if settle is None:
        return _auth_status(binary, "location-status")
    env = dict(os.environ)
    env["DITING_LOC_SETTLE"] = repr(float(settle))
    # Give the subprocess a beat beyond its own settle bound to exit cleanly.
    return _auth_status(binary, "location-status", env=env,
                        timeout=float(settle) + 3.0)


def bluetooth_authorization_status(binary: str) -> str:
    """Read-only Bluetooth TCC status via `bluetooth-authorization` (no
    prompt, no radio): one of authorized / denied / not_determined /
    restricted / unknown."""
    return _auth_status(binary, "bluetooth-authorization")


def notification_status(binary: str) -> str:
    """Read-only Notifications TCC status via `notification-status` (a
    `getNotificationSettings` read — never prompts): authorized /
    denied / not_determined / unknown. Lets `setup` tell a pending
    Notifications prompt (not yet answered) from a settled denial, the
    same way Location/Bluetooth do, instead of collapsing to a bool.
    Exit codes: 0 authorized/provisional, 3 denied, 4 notDetermined,
    2 timeout/unknown (→ `unknown`)."""
    return _auth_status(binary, "notification-status")


def location_authorized(binary: str) -> bool:
    return location_status(binary) == "authorized"


def bluetooth_authorized(binary: str) -> bool:
    return bluetooth_authorization_status(binary) == "authorized"


def has_location_status_subcommand(binary: str) -> bool:
    return _help_mentions(binary, "location-status")


def has_bluetooth_authorization_subcommand(binary: str) -> bool:
    return _help_mentions(binary, "bluetooth-authorization")


_HELP_BLOB_CACHE: dict[tuple[str, int, int], bytes] = {}


def _help_mentions(binary: str, token: str) -> bool:
    if subprocess.run is _ORIG_SUBPROCESS_RUN:
        try:
            st = os.stat(binary)
        except FileNotFoundError:
            return False
        except OSError:
            st = None
        if st is not None and os.path.isfile(binary):
            cache_key = (binary, st.st_mtime_ns, st.st_size)
            cached = _HELP_BLOB_CACHE.get(cache_key)
            if cached is not None:
                return token.encode() in cached
            try:
                proc = subprocess.run(
                    [binary, "--help"], capture_output=True, timeout=5, check=False
                )
            except (subprocess.TimeoutExpired, OSError):
                # Do not cache transient timeouts/errors.
                return False
            blob = (proc.stdout or b"") + (proc.stderr or b"")
            if blob:
                if len(_HELP_BLOB_CACHE) >= 16:
                    _HELP_BLOB_CACHE.clear()
                _HELP_BLOB_CACHE[cache_key] = blob
            return token.encode() in blob
    try:
        proc = subprocess.run(
            [binary, "--help"], capture_output=True, timeout=5, check=False
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    blob = (proc.stdout or b"") + (proc.stderr or b"")
    return token.encode() in blob


def has_notification_permission(binary: str) -> bool:
    """Probe whether ``binary`` has Notifications TCC granted.

    Runs the helper's ``notification-status`` subcommand, which exits 0
    only when ``UNUserNotificationCenter`` reports ``.authorized`` /
    ``.provisional``. Every other outcome (denied / notDetermined /
    timeout) is non-zero → False. A helper that predates the subcommand
    returns a non-zero "unknown subcommand" rc, which also reads as
    False — callers gate on :func:`has_notification_status_subcommand`
    first to distinguish "not granted" from "cannot verify".
    """
    try:
        proc = subprocess.run(
            _helper_argv(binary, "notification-status"),
            capture_output=True, timeout=8, check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return False
    return proc.returncode == 0


def has_notification_status_subcommand(binary: str) -> bool:
    """Probe whether ``binary`` understands ``notification-status``.

    Helpers built before this subcommand shipped cannot verify the
    Notifications grant; the caller then reports it as unknown rather
    than a false negative. Detected by grepping ``--help`` (cheap, no
    permissions), the same trick as :func:`has_ble_scan_subcommand`.
    """
    return _help_mentions(binary, "notification-status")


def has_ble_scan_subcommand(binary: str) -> bool:
    """Probe whether ``binary`` understands ``ble-scan``.

    A 0.4.0-era helper bundle that the user installed via the README's
    recommended ``mv diting-tianer.app /Applications/`` step will
    still be found by :func:`find_helper` after upgrading to 0.5.0 and
    happily answers the ``scan`` subcommand — but it has no
    ``ble-scan``, so spawning it for the BLE poller produces a silent
    rc=64 and the BLE panel wedges on "scanning…" forever. We probe by
    running ``--help`` (cheap, no permissions needed) and looking for
    the subcommand in the output. The 0.5.0+ helper lists ``ble-scan``
    in its --help text; older builds do not.
    """
    return _help_mentions(binary, "ble-scan")


def bundle_path(binary: str) -> str | None:
    """Resolve the .app directory enclosing a helper binary, or None."""
    p = Path(binary).resolve()
    for ancestor in [p, *p.parents]:
        if ancestor.suffix == ".app":
            return str(ancestor)
    return None


_ASSOCIATE_EXIT_TO_CODE: dict[int, str] = {
    5: "enterprise_unsupported",
    6: "cancelled",
    7: "auth_failed",
    8: "ssid_not_found",
}


def associate(
    binary: str,
    ssid: str,
    *,
    bssid: str | None = None,
    timeout: float = 90.0,
) -> AssociateResult:
    """Run `<binary> associate --ssid <SSID> [--bssid <BSSID>]` and
    decode the JSON status.

    Stdin is closed empty: this implementation only drives the
    helper's Keychain-or-AppKit-sheet path. A future caller that
    wants to pass a password in directly would extend this API
    with an explicit ``password`` kwarg piped on stdin — the
    helper already supports it.

    The timeout is generous (90 s) because the helper may sit on
    its AppKit password sheet waiting for the user. A subprocess
    crash, JSON-decode failure, or non-mapped exit code degrades
    to ``error_code="unknown"`` so callers always get an
    `AssociateResult`.
    """
    argv = _helper_argv(binary, "associate", "--ssid", ssid)
    if bssid:
        argv += ["--bssid", bssid]
    env = dict(os.environ)
    env["DITING_LANG"] = i18n.get_lang()
    try:
        proc = _run_helper_subprocess(
            argv,
            timeout=timeout,
            stdin_bytes=b"",
            env=env,
        )
    except subprocess.TimeoutExpired:
        return AssociateResult(
            ok=False,
            error_code="unknown",
            error_message="helper timed out",
        )
    except OSError as exc:
        return AssociateResult(
            ok=False,
            error_code="unknown",
            error_message=str(exc),
        )
    payload: dict = {}
    if proc.stdout:
        try:
            decoded = json.loads(proc.stdout)
            if isinstance(decoded, dict):
                payload = decoded
        except json.JSONDecodeError:
            payload = {}
    if proc.returncode == 0 and payload.get("ok") is True:
        return AssociateResult(
            ok=True,
            bssid=(payload.get("bssid") or None),
            keychain_saved=bool(payload.get("keychain_saved")),
        )
    json_code = payload.get("code")
    if isinstance(json_code, str) and json_code in _ASSOCIATE_EXIT_TO_CODE.values():
        code = json_code
    else:
        code = _ASSOCIATE_EXIT_TO_CODE.get(proc.returncode, "unknown")
    message = payload.get("error") if isinstance(payload.get("error"), str) else None
    if message is None and proc.stderr:
        message = proc.stderr.decode(errors="replace").strip() or None
    return AssociateResult(
        ok=False,
        error_code=code,  # type: ignore[arg-type]
        error_message=message,
    )


def try_build() -> str | None:
    """Run helper/build.sh if the source tree is reachable.

    Returns the binary path on success, None if Swift isn't installed,
    the source isn't reachable (e.g. diting was pip-installed without
    the Swift sources), or the build fails.
    """
    # Walk up from this module to find the repo root that ships the
    # `helper/` directory. diting is normally installed editable
    # via `uv sync`, so __file__ points inside the repo's src/.
    repo_root = Path(__file__).resolve().parents[2]
    helper_dir = repo_root / "helper"
    build_script = helper_dir / "build.sh"
    if not build_script.is_file():
        return None
    if shutil.which("swift") is None:
        return None
    try:
        subprocess.run(
            ["/bin/bash", str(build_script)],
            cwd=helper_dir, check=True,
            capture_output=True, timeout=300,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError):
        return None
    return find_helper()
