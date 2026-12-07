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
import re
import subprocess
import sys
import urllib.request

# Same repo + install URL the README documents. `DITING_REPO` mirrors the
# installer's override so tests (and forks) can retarget.
REPO = os.environ.get("DITING_REPO", "chenchaoyi/diting")
LATEST_API_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
LATEST_PAGE_URL = f"https://github.com/{REPO}/releases/latest"
INSTALL_SH_URL = f"https://raw.githubusercontent.com/{REPO}/main/install.sh"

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

        if mirror == "github":
            assert last_exc is not None
            raise last_exc

    for url in _candidate_urls(LATEST_PAGE_URL, mirror=mirror):
        if url == LATEST_PAGE_URL:
            continue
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


def _is_rosetta_on_arm64() -> bool:
    """True when this process is running under Rosetta 2 on Apple Silicon."""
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


def run_installer(tag: str, *, lang: str | None = None,
                  timeout: float = 30.0) -> int:
    """Fetch tag-pinned `install.sh` (with CN mirror fallback) and run it
    via `bash -s`, pinning `DITING_VERSION` to `tag` so the install resolves
    to exactly the version we reported (no re-resolution race). Returns the
    installer's exit code."""
    script: bytes | None = None
    last_exc: Exception | None = None
    for url in _candidate_urls(install_sh_url(tag)):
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
