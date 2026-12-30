#!/usr/bin/env python3
"""Submit a signed macOS archive to Apple notarization, staple, and validate.

Supports two credential modes:
  1. Keychain profile: `DITING_NOTARY_PROFILE`
  2. App Store Connect API key: `DITING_NOTARY_KEY`, `DITING_NOTARY_KEY_ID`,
     and `DITING_NOTARY_ISSUER`

Submits once via `xcrun notarytool submit --wait --output-format json`, retries
`xcrun stapler staple` only on transient CloudKit transport loss (`Code=-1005`),
and validates with `xcrun stapler validate` when `--bundle` is provided.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable, Mapping
import json
import os
from pathlib import Path
import subprocess
import time


def has_notary_credentials(env: Mapping[str, str]) -> bool:
    if env.get("DITING_NOTARY_PROFILE", "").strip():
        return True
    return all(
        env.get(k, "").strip()
        for k in ("DITING_NOTARY_KEY", "DITING_NOTARY_KEY_ID", "DITING_NOTARY_ISSUER")
    )


def notarize(
    archive: Path,
    bundle: Path | None,
    env: Mapping[str, str],
    *,
    run: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run,
    pause: Callable[[float], None] = time.sleep,
) -> None:
    args = ["xcrun", "notarytool", "submit", str(archive)]
    profile = env.get("DITING_NOTARY_PROFILE", "").strip()
    if profile:
        args += ["--keychain-profile", profile]
    elif all(
        env.get(k, "").strip()
        for k in ("DITING_NOTARY_KEY", "DITING_NOTARY_KEY_ID", "DITING_NOTARY_ISSUER")
    ):
        args += [
            "--key",
            env["DITING_NOTARY_KEY"].strip(),
            "--key-id",
            env["DITING_NOTARY_KEY_ID"].strip(),
            "--issuer",
            env["DITING_NOTARY_ISSUER"].strip(),
        ]
    else:
        raise ValueError("Notarization credentials are incomplete")

    result = run(args + ["--wait", "--output-format", "json"], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError("Notarization submission failed; inspect Apple status before retrying")
    try:
        status = json.loads(result.stdout)["status"]
    except (KeyError, ValueError, TypeError):
        raise ValueError("Notarization did not return a valid JSON status") from None
    if status != "Accepted":
        raise ValueError(f"Apple did not accept this package (status={status!r})")
    print("Notarization accepted.", flush=True)

    if bundle is None:
        return

    for attempt in range(3):
        result = run(
            ["xcrun", "stapler", "staple", str(bundle)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if result.returncode == 0:
            break
        lost_connection = "NSURLErrorDomain Code=-1005" in (
            (result.stdout or "") + (result.stderr or "")
        )
        if result.returncode != 68 or not lost_connection or attempt == 2:
            raise ValueError("Could not staple the accepted ticket to bundle")
        print("Apple ticket lookup connection dropped (-1005); retrying staple...", flush=True)
        pause((2.0, 5.0)[attempt])

    result = run(
        ["xcrun", "stapler", "validate", str(bundle)],
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode != 0:
        raise ValueError("Stapled ticket validation failed")
    print("Ticket stapled and validated.", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--bundle", type=Path, default=None)
    args = parser.parse_args()
    if not args.archive.is_file():
        raise SystemExit(f"Notarization archive missing: {args.archive}")
    if args.bundle is not None and not args.bundle.is_dir():
        raise SystemExit(f"Bundle directory missing: {args.bundle}")
    try:
        notarize(args.archive, args.bundle, os.environ)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        # Never echo subprocess argv or credential-bearing environment values.
        msg = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise SystemExit(f"Notarization stopped: {msg}") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
