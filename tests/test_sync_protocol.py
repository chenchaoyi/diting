"""Cross-repo protocol & BLE/OUI asset sync tests (`scripts/sync_protocol.py`)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "sync_protocol.py"


def _load_sync_module():
    spec = importlib.util.spec_from_file_location("sync_protocol", _SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sync_protocol_copies_artifacts_and_detects_drift(tmp_path):
    """sync_protocol copies protocol/ + BLE/OUI tables to a target mobile repo,
    reports zero drift on `--check`, and flags modified files as drifted."""
    mod = _load_sync_module()
    fake_mobile = tmp_path / "diting-mobile"
    fake_mobile.mkdir()

    # Initial check detects missing files.
    assert mod.main(["--mobile-dir", str(fake_mobile), "--check"]) == 1

    # Sync without regenerating or running flutter.
    rc = mod.main([
        "--mobile-dir", str(fake_mobile),
        "--no-regenerate",
        "--no-verify",
    ])
    assert rc == 0
    assert (fake_mobile / "protocol" / "manifest.json").is_file()
    assert (fake_mobile / "protocol" / "fixtures" / "ble-decoder-fixtures.json").is_file()
    assert (fake_mobile / "assets" / "ble" / "bluetooth_vendors.json").is_file()
    assert (fake_mobile / "assets" / "ble" / "bluetooth_member_uuids.json").is_file()
    assert (fake_mobile / "assets" / "ble" / "bluetooth_gatt_services.json").is_file()
    assert (fake_mobile / "assets" / "oui" / "oui.json").is_file()

    # Check passes cleanly after sync.
    assert mod.main(["--mobile-dir", str(fake_mobile), "--check"]) == 0

    # Mutate one synced artifact -> drift detected.
    target = fake_mobile / "protocol" / "fixtures" / "ble-decoder-fixtures.json"
    target.write_text('{"drifted": true}\n', encoding="utf-8")
    assert mod.main(["--mobile-dir", str(fake_mobile), "--check"]) == 1
