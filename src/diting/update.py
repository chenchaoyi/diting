"""Self-update for the installed `diting` binary.

`diting update` resolves the latest GitHub release, compares it with the
running version, and (unless `--check`) re-runs the canonical one-line
installer pinned to that version — so the frozen binary AND the Swift
helper bundle both refresh through the single source of truth (`install.sh`),
rather than this module re-implementing download / verify / extract.

Network calls go through `urllib` (no third-party deps in the frozen
binary). Everything here is import-light and side-effect-free at module
load so `diting --version` / `capabilities` stay fast.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

# Same repo + install URL the README documents. `DITING_REPO` mirrors the
# installer's override so tests (and forks) can retarget.
REPO = os.environ.get("DITING_REPO", "chenchaoyi/diting")
LATEST_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
LATEST_PAGE_URL = f"https://github.com/{REPO}/releases/latest"
INSTALL_SH_URL = f"https://raw.githubusercontent.com/{REPO}/main/install.sh"
SHORT_INSTALL_URLS: tuple[str, ...] = (
    "https://ccy.dev/diting/install",
    "https://ccy.pub/diting/install",
)

# Mirror proxy ladder — mirrors `install.sh`'s `_MIRROR_PROXY_CHAIN`.
_MIRROR_PROXIES: tuple[str, ...] = (
    "https://ghfast.top/",
    "https://gh-proxy.com/",
    "https://ghproxy.net/",
)
_TAG_IN_URL_RE = re.compile(r"/tag/(v?[0-9][^\s/?#]*)")

_UA = "diting-update"


def install_sh_url(tag: str) -> str:
    """Return the tag-pinned `install.sh` URL on raw.githubusercontent.com."""
    return f"https://raw.githubusercontent.com/{REPO}/{tag}/install.sh"


def _candidate_urls(github_url: str, *, mirror: str | None = None) -> list[str]:
    """Build the ordered URL ladder honoring `DITING_INSTALL_MIRROR`."""
    raw = (
        mirror
        if mirror is not None
        else os.environ.get("DITING_INSTALL_MIRROR", "auto")
    ).strip()
    if not raw or raw == "auto":
        return [github_url, *(f"{p}{github_url}" for p in _MIRROR_PROXIES)]
    if raw == "github":
        return [github_url]
    if raw == "ghproxy":
        return [f"{p}{github_url}" for p in _MIRROR_PROXIES]
    if raw.startswith(("http://", "https://")):
        prefix = raw.rstrip("/") + "/"
        return [github_url, f"{prefix}{github_url}"]
    raise ValueError(
        f"unknown DITING_INSTALL_MIRROR value: {raw!r} "
        "(expected auto|github|ghproxy|<http(s)://proxy/>)"
    )


def normalize(version: str) -> str:
    """Strip a leading `v` so `v2.0.5` and `2.0.5` compare equal."""
    return version[1:] if version.startswith("v") else version


def version_tuple(version: str) -> tuple[int, ...]:
    """Parse a dotted version into an int tuple for ordering. The
    pre-release suffix (`-rc1`, `+build`) is dropped; non-numeric
    components degrade to 0 rather than raising."""
    core = normalize(version).split("-")[0].split("+")[0]
    out: list[int] = []
    for part in core.split("."):
        try:
            out.append(int(part))
        except ValueError:
            out.append(0)
    return tuple(out)


def is_newer(latest: str, current: str) -> bool:
    """True iff `latest` orders strictly after `current`."""
    return version_tuple(latest) > version_tuple(current)


def fetch_latest_tag(*, timeout: float = 10.0) -> str:
    """Return the latest release tag (e.g. `v2.0.5`) from the GitHub API,
    falling back through the CN mirror redirect chain when direct API access
    fails and `DITING_INSTALL_MIRROR` permits mirrors. When
    `DITING_INSTALL_MIRROR=ghproxy` is set explicitly, query the mirror
    redirect chain first instead of waiting for a direct `api.github.com`
    timeout."""
    last_exc: Exception | None = None
    mirror = os.environ.get("DITING_INSTALL_MIRROR", "auto").strip()

    if mirror != "ghproxy":
        req = urllib.request.Request(
            LATEST_API_URL,
            headers={"Accept": "application/vnd.github+json", "User-Agent": _UA},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                data = json.load(resp)
            tag = data.get("tag_name")
            if tag:
                return tag
            last_exc = RuntimeError("releases/latest response had no tag_name")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc

    for url in _candidate_urls(LATEST_PAGE_URL, mirror=mirror):
        try:
            mreq = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(mreq, timeout=timeout) as resp:  # noqa: S310
                final_url = getattr(resp, "geturl", lambda: "")() or ""
            m = _TAG_IN_URL_RE.search(final_url)
            if m:
                return m.group(1)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc

    if last_exc is None:
        last_exc = RuntimeError("could not resolve latest release tag from mirror")
    raise last_exc


from ._helper import _is_rosetta_on_arm64


def is_homebrew_install(executable: str | Path | None = None) -> bool:
    """True when the running frozen `diting` binary belongs to a Homebrew Cask
    installation (`.../Caskroom/diting/<version>/...`)."""
    target = Path(executable) if executable is not None else Path(sys.executable)
    try:
        resolved = target.resolve().as_posix()
    except OSError:
        resolved = target.as_posix()
    return "/Caskroom/diting/" in resolved


def _is_menubar_lock_held(state_root: Path) -> bool:
    """Return True iff a live ``diting.app`` Menu Bar instance holds ``menubar.lock``."""
    import fcntl

    lock_path = state_root / "menubar.lock"
    if not lock_path.is_file():
        return False
    fd = -1
    try:
        fd = os.open(str(lock_path), os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            return False
    except OSError:
        return False
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _read_menubar_lock_pid(state_root: Path) -> int | None:
    """Return the PID recorded in ``menubar.lock`` iff it belongs to a running
    ``diting-app`` / ``diting-tianer`` Menu Bar process."""
    lock_path = state_root / "menubar.lock"
    try:
        raw = lock_path.read_text(encoding="utf-8").strip()
        pid = int(raw)
    except (OSError, ValueError):
        return None
    if pid <= 1 or pid == os.getpid():
        return None
    try:
        os.kill(pid, 0)
    except OSError:
        return None
    # Verify via sysctl/ps procpath without touching mocked subprocess.run:
    # use ctypes proc_pidpath on Darwin so we never signal unrelated PIDs.
    try:
        import ctypes
        import ctypes.util

        libc_path = ctypes.util.find_library("c")
        if libc_path:
            libc = ctypes.CDLL(libc_path)
            buf = ctypes.create_string_buffer(4096)
            rc = libc.proc_pidpath(ctypes.c_int(pid), buf, ctypes.c_uint32(4096))
            if rc > 0:
                exe = buf.value.decode("utf-8", errors="replace")
                base = Path(exe).name
                if base not in ("diting-app", "diting-tianer"):
                    return None
                return pid
    except Exception:  # noqa: BLE001
        pass
    return None


def _terminate_menubar_and_wait_lock_release(
    state_root: Path,
    *,
    timeout: float = 2.0,
) -> None:
    """Ensure any lingering pre-upgrade ``diting-app`` / ``diting-tianer`` Menu Bar
    instance holding ``menubar.lock`` exits before launching the new bundle."""
    import signal
    import time

    if not _is_menubar_lock_held(state_root):
        return
    pid = _read_menubar_lock_pid(state_root)
    if pid is None:
        return
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.kill(pid, sig)
        except OSError:
            return
        deadline = time.monotonic() + (timeout * 0.5)
        while time.monotonic() < deadline:
            if not _is_menubar_lock_held(state_root):
                return
            time.sleep(0.05)


def run_homebrew_upgrade(
    *,
    brew_bin: str | None = None,
    app_bundle: Path | None = None,
) -> int:
    """Delegate an upgrade to ``brew upgrade --cask diting`` and restore active
    ``diting daemon`` / ``diting.app`` Menu Bar services afterwards."""
    from . import daemon as _daemon

    brew = brew_bin or shutil.which("brew")
    if not brew:
        for candidate in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                brew = candidate
                break
    if not brew:
        raise FileNotFoundError("Homebrew (`brew`) not found on PATH")

    state_root = _daemon.state_dir()
    had_plist = _daemon.launch_agent_plist_path().is_file()
    was_daemon_running, _ = _daemon.is_daemon_running(state_root, exclude_self=False)
    was_menubar_running = _is_menubar_lock_held(state_root)

    cmd = (
        ["/usr/bin/arch", "-arm64", brew, "upgrade", "--cask", "diting"]
        if _is_rosetta_on_arm64()
        else [brew, "upgrade", "--cask", "diting"]
    )
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        return proc.returncode

    brew_diting = Path(brew).resolve().parent / "diting"
    diting_cli = (
        str(brew_diting)
        if brew_diting.is_file() and os.access(brew_diting, os.X_OK)
        else shutil.which("diting")
    )
    if diting_cli and (had_plist or was_daemon_running):
        action = "install" if had_plist else "restart"
        restore_cmd = (
            ["/usr/bin/arch", "-arm64", diting_cli, "daemon", action]
            if _is_rosetta_on_arm64()
            else [diting_cli, "daemon", action]
        )
        try:
            subprocess.run(
                restore_cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=25.0,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            pass

    if was_menubar_running or had_plist:
        _terminate_menubar_and_wait_lock_release(state_root)
        candidates = (
            [app_bundle]
            if app_bundle is not None
            else [
                Path("/Applications/diting.app"),
                Path.home() / "Applications" / "diting.app",
                Path.home() / "Library" / "Application Support" / "diting" / "diting.app",
            ]
        )
        for bundle in candidates:
            if bundle.is_dir():
                try:
                    subprocess.run(
                        ["/usr/bin/open", "-g", "-n", str(bundle)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=10.0,
                        check=False,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
                break

    return 0


def run_installer(tag: str, *, lang: str | None = None,
                  timeout: float = 30.0) -> int:
    """Fetch tag-pinned `install.sh` (with CN mirror + first-party `ccy.dev` /
    `ccy.pub` short-URL fallbacks) and run it via `bash -s`, pinning
    `DITING_VERSION` to `tag` so the install resolves to the exact version we
    reported (no re-resolution race). Returns the installer's exit code."""
    script: bytes | None = None
    last_exc: Exception | None = None
    mirror = os.environ.get("DITING_INSTALL_MIRROR", "auto").strip()
    urls = list(_candidate_urls(install_sh_url(tag), mirror=mirror))
    if REPO == "chenchaoyi/diting" and mirror != "github":
        for short_url in SHORT_INSTALL_URLS:
            if short_url not in urls:
                urls.append(short_url)
    for url in urls:
        req = urllib.request.Request(url, headers={"User-Agent": _UA})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
                candidate = resp.read()
            if not (
                candidate.startswith(b"#!/usr/bin/env bash")
                or candidate.startswith(b"#!/bin/bash")
            ):
                raise RuntimeError(f"unexpected install.sh payload from {url}")
            script = candidate
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    if script is None:
        assert last_exc is not None
        raise last_exc
    env = dict(os.environ)
    env["DITING_VERSION"] = tag
    if lang:
        env["DITING_LANG"] = lang
    cmd = (
        ["/usr/bin/arch", "-arm64", "bash", "-s"]
        if _is_rosetta_on_arm64()
        else ["bash", "-s"]
    )
    proc = subprocess.run(cmd, input=script, env=env)
    return proc.returncode
