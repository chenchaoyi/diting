#!/usr/bin/env python3
"""Regenerate and sync canonical companion-protocol + BLE/OUI assets to `diting-mobile`.

`wifiscope` is the single source of truth for:
  - `src/diting/companion/protocol/` (schemas, golden fixtures, BLE decoder
    golden vectors, `manifest.json`) -> `<mobile>/protocol/`
  - `src/diting/data/bluetooth_vendors.json` -> `<mobile>/assets/ble/`
  - `src/diting/data/bluetooth_member_uuids.json` -> `<mobile>/assets/ble/`
  - `src/diting/data/bluetooth_gatt_services.json` -> `<mobile>/assets/ble/`
  - `src/diting/data/wifi_ouis.json` -> `<mobile>/assets/oui/oui.json`

Usage:
  uv run python scripts/sync_protocol.py                # regenerate + sync + verify
  uv run python scripts/sync_protocol.py --check        # read-only drift check
  uv run python scripts/sync_protocol.py --no-verify    # skip flutter conformance test
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PROTOCOL_SRC = _REPO_ROOT / "src" / "diting" / "companion" / "protocol"
_DATA_SRC = _REPO_ROOT / "src" / "diting" / "data"

# Shared lookup tables mirrored from desktop into mobile Flutter assets.
SHARED_DATA_ASSETS: tuple[tuple[str, str], ...] = (
    ("bluetooth_vendors.json", "assets/ble/bluetooth_vendors.json"),
    ("bluetooth_member_uuids.json", "assets/ble/bluetooth_member_uuids.json"),
    ("bluetooth_gatt_services.json", "assets/ble/bluetooth_gatt_services.json"),
    ("bluetooth_appearances.json", "assets/ble/bluetooth_appearances.json"),
    ("wifi_ouis.json", "assets/oui/oui.json"),
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect_protocol_files(protocol_src: Path = _PROTOCOL_SRC) -> list[str]:
    """Return all relative paths owned by `manifest.json`, plus `manifest.json`."""
    manifest_path = protocol_src / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    artifacts = sorted(manifest.get("artifacts", {}).keys())
    return [*artifacts, "manifest.json"]


def sync_to_mobile(
    mobile_dir: Path,
    *,
    protocol_src: Path = _PROTOCOL_SRC,
    data_src: Path = _DATA_SRC,
    include_assets: bool = True,
    check_only: bool = False,
) -> list[str]:
    """Sync (or check) protocol artifacts and shared data tables into `mobile_dir`.

    Returns a list of relative destination paths that differed (updated when
    `check_only=False`, drifted when `check_only=True`).
    """
    mobile_dir = mobile_dir.resolve()
    if not mobile_dir.is_dir():
        raise FileNotFoundError(f"mobile repo directory not found: {mobile_dir}")

    pairs: list[tuple[Path, Path, str]] = []
    for rel in collect_protocol_files(protocol_src):
        pairs.append((protocol_src / rel, mobile_dir / "protocol" / rel, f"protocol/{rel}"))

    if include_assets:
        for src_name, dst_rel in SHARED_DATA_ASSETS:
            src_path = data_src / src_name
            if src_path.is_file():
                pairs.append((src_path, mobile_dir / dst_rel, dst_rel))

    changed: list[str] = []
    for src, dst, label in pairs:
        if not src.is_file():
            raise FileNotFoundError(f"missing source artifact: {src}")
        same = dst.is_file() and _sha256(src) == _sha256(dst)
        if same:
            continue
        changed.append(label)
        if not check_only:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    return changed


def regenerate_protocol(protocol_src: Path = _PROTOCOL_SRC) -> dict[str, str]:
    """Run the canonical protocol generator in-process."""
    src_root = str(_REPO_ROOT / "src")
    if src_root not in sys.path:
        sys.path.insert(0, src_root)
    from diting.companion.protocol._generate import generate

    return generate(protocol_src)


def verify_mobile_conformance(mobile_dir: Path) -> int:
    """Run `flutter test test/protocol/conformance_test.dart` in `mobile_dir`."""
    proc = subprocess.run(
        ["flutter", "test", "test/protocol/conformance_test.dart"],
        cwd=str(mobile_dir),
        check=False,
    )
    return proc.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Regenerate and sync companion-protocol + BLE/OUI assets to diting-mobile.",
    )
    parser.add_argument(
        "--mobile-dir",
        type=Path,
        default=_REPO_ROOT.parent / "diting-mobile",
        help="Path to sibling diting-mobile checkout (default: ../diting-mobile)",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Read-only drift check; exit non-zero if any synced file differs.",
    )
    parser.add_argument(
        "--no-regenerate",
        action="store_true",
        help="Skip running diting.companion.protocol._generate before syncing.",
    )
    parser.add_argument(
        "--no-assets",
        action="store_true",
        help="Only sync protocol/ artifacts; skip shared BLE/OUI JSON assets.",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Skip running flutter conformance_test.dart after syncing.",
    )
    args = parser.parse_args(argv)

    if not args.check and not args.no_regenerate:
        hashes = regenerate_protocol()
        print(f"sync_protocol: regenerated {len(hashes)} protocol artifacts")

    try:
        diff = sync_to_mobile(
            args.mobile_dir,
            include_assets=not args.no_assets,
            check_only=args.check,
        )
    except FileNotFoundError as exc:
        print(f"sync_protocol: error: {exc}", file=sys.stderr)
        return 2

    if args.check:
        if diff:
            print("sync_protocol: DRIFT DETECTED:", file=sys.stderr)
            for item in diff:
                print(f"  - {item}", file=sys.stderr)
            return 1
        print("sync_protocol: OK (no drift)")
        return 0

    if diff:
        print(f"sync_protocol: updated {len(diff)} file(s) in {args.mobile_dir}:")
        for item in diff:
            print(f"  + {item}")
    else:
        print(f"sync_protocol: {args.mobile_dir} already up to date")

    if not args.no_verify:
        rc = verify_mobile_conformance(args.mobile_dir)
        if rc != 0:
            print(f"sync_protocol: mobile conformance_test failed (rc={rc})", file=sys.stderr)
            return rc

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
