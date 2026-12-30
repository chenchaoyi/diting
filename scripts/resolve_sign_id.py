#!/usr/bin/env python3
"""Resolve the macOS code-signing identity for `helper/build.sh` and releases.

Local builds outside CI prefer an installed `Developer ID Application: ...`
identity so reinstalling `diting.app` preserves macOS TCC permissions (Location
Services, Bluetooth, Camera, Notifications) via the stable Developer ID Team
Designated Requirement rather than an ephemeral per-build ad-hoc cdhash.

CI builds without `DITING_CODESIGN_IDENTITY` and explicit opt-outs
(`DITING_ALLOW_ADHOC=1` or `DITING_CODESIGN_IDENTITY=-`) fall back cleanly to
ad-hoc signing (`-`).
"""

from __future__ import annotations

from collections.abc import Mapping
import os
from pathlib import Path
import re
import subprocess
import sys

DEV_ID_PATTERN = re.compile(r'"(Developer ID Application:[^"]+)"')
TEAM_PATTERN = re.compile(r"^TeamIdentifier=([A-Z0-9]{10})$", re.MULTILINE)


def parse_developer_id_identities(output: str) -> list[str]:
    """Return unique `Developer ID Application` identities in keychain order."""
    seen: set[str] = set()
    identities: list[str] = []
    for match in DEV_ID_PATTERN.finditer(output):
        identity = match.group(1).strip()
        if identity and identity not in seen:
            seen.add(identity)
            identities.append(identity)
    return identities


def parse_team_identifier(codesign_output: str) -> str:
    match = TEAM_PATTERN.search(codesign_output)
    return match.group(1) if match else ""


def resolve_sign_id(
    env: Mapping[str, str],
    identities_output: str,
    installed_team: str = "",
) -> tuple[str, str]:
    """Return `(sign_id, source)` where empty `sign_id` means ad-hoc (`-`)."""
    explicit = env.get("DITING_CODESIGN_IDENTITY", "").strip()
    if env.get("DITING_ALLOW_ADHOC", "").strip() == "1" or explicit == "-":
        return "", "adhoc-explicit"
    if explicit:
        return explicit, "env"
    if env.get("CI", "").strip():
        return "", "ci-adhoc"
    identities = parse_developer_id_identities(identities_output)
    if not identities:
        return "", "none"
    if installed_team:
        suffix = f"({installed_team})"
        for identity in identities:
            if suffix in identity:
                return identity, "auto"
    return identities[0], "auto"


def _installed_app_team() -> str:
    candidates = [
        Path.home() / "Library" / "Application Support" / "diting" / "diting.app",
        Path("/Applications/diting.app"),
    ]
    for bundle in candidates:
        if not bundle.exists():
            continue
        proc = subprocess.run(
            ["codesign", "-dv", "--verbose=4", str(bundle)],
            capture_output=True,
            text=True,
            check=False,
        )
        team = parse_team_identifier(proc.stdout + "\n" + proc.stderr)
        if team:
            return team
    return ""


def _keychain_identities_output() -> str:
    proc = subprocess.run(
        ["security", "find-identity", "-v", "-p", "codesigning"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout + "\n" + proc.stderr


def main() -> int:
    explicit = os.environ.get("DITING_CODESIGN_IDENTITY", "").strip()
    if (
        os.environ.get("DITING_ALLOW_ADHOC", "").strip() == "1"
        or explicit
        or os.environ.get("CI", "").strip()
    ):
        sign_id, source = resolve_sign_id(os.environ, "")
    else:
        sign_id, source = resolve_sign_id(
            os.environ,
            _keychain_identities_output(),
            installed_team=_installed_app_team(),
        )
    if "--describe" in sys.argv:
        print(f"{source}\t{sign_id}")
    else:
        print(sign_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
