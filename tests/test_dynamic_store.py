"""_dynamic_store — the SCDynamicStore CachedScanRecord fallback.

Hermetic: the SCDynamicStore* calls are monkeypatched; the
NSKeyedArchiver bplist is built with plistlib so the parse path runs
for real. The interesting contract is BSSID normalization — macOS
formats these octets without zero-padding (``3c:b``), which must heal
to the canonical spelling at this boundary.
"""

from __future__ import annotations

import plistlib

import diting._dynamic_store as ds


def _keyed_archive(fields: dict[str, object]) -> bytes:
    """A minimal NSKeyedArchiver-shaped bplist _resolve_ns_dict accepts."""
    objects: list[object] = ["$null"]
    keys, vals = [], []
    for k, v in fields.items():
        objects.append(k)
        keys.append(plistlib.UID(len(objects) - 1))
        objects.append(v)
        vals.append(plistlib.UID(len(objects) - 1))
    objects.append({"NS.keys": keys, "NS.objects": vals})
    root = plistlib.UID(len(objects) - 1)
    return plistlib.dumps(
        {"$top": {"root": root}, "$objects": objects},
        fmt=plistlib.FMT_BINARY,
    )


def test_cached_bssid_normalized(monkeypatch):
    csr = _keyed_archive({
        "BSSID": "40:fe:95:8a:3c:b",   # macOS's un-padded spelling
        "SSID_STR": "tedo_5G",
        "AGE": 100,
    })
    monkeypatch.setattr(ds, "SCDynamicStoreCreate", lambda *a: object())
    monkeypatch.setattr(
        ds, "SCDynamicStoreCopyValue",
        lambda store, key: {"CHANNEL": 157, "CachedScanRecord": csr},
    )
    out = ds.read_current_identity("en0")
    assert out.bssid == "40:fe:95:8a:3c:0b"  # healed
    assert out.ssid == "tedo_5G"
    assert out.channel == 157


def test_stale_record_ignored(monkeypatch):
    csr = _keyed_archive({
        "BSSID": "40:fe:95:8a:3c:0b",
        "SSID_STR": "tedo_5G",
        "AGE": 60_000,  # > _MAX_AGE_MS
    })
    monkeypatch.setattr(ds, "SCDynamicStoreCreate", lambda *a: object())
    monkeypatch.setattr(
        ds, "SCDynamicStoreCopyValue",
        lambda store, key: {"CHANNEL": 157, "CachedScanRecord": csr},
    )
    out = ds.read_current_identity("en0")
    assert out.bssid is None
    assert out.ssid is None
    assert out.channel == 157  # top-level field still trusted


def test_unpadded_or_uppercase_redacted_bssid_filtered_and_bool_channel_rejected(monkeypatch):
    """macOS unpadded `2:0:0:0:0:0` or uppercase `02:00:00:00:00:00` placeholder
    must never normalize into a fake valid BSSID, and bool `True` must never be
    accepted as `channel=1`."""
    monkeypatch.setattr(ds, "_CACHED_STORE", None)
    monkeypatch.setattr(ds, "SCDynamicStoreCreate", lambda *a: object())

    for placeholder in ("2:0:0:0:0:0", "02:00:00:00:00:00", "02:00:00:00:00:0"):
        csr = _keyed_archive({
            "BSSID": placeholder,
            "SSID_STR": "\x1b[31mOffice\x1b[0m",
            "CHANNEL": True,
            "AGE": 50,
        })
        monkeypatch.setattr(
            ds,
            "SCDynamicStoreCopyValue",
            lambda _s, _k, payload=csr: {"CHANNEL": True, "CachedScanRecord": payload},
        )
        out = ds.read_current_identity("en0")
        assert out.bssid is None, f"redacted placeholder {placeholder!r} leaked as {out.bssid!r}"
        assert out.ssid == "Office"
        assert out.channel is None


def test_corrupt_keyed_archive_oob_uid_and_store_errors_fail_soft(monkeypatch):
    """Out-of-bounds `plistlib.UID`, non-dict `$objects`, and raising
    `SCDynamicStoreCopyValue` must degrade cleanly without raising."""
    monkeypatch.setattr(ds, "_CACHED_STORE", None)
    monkeypatch.setattr(ds, "SCDynamicStoreCreate", lambda *a: object())

    # 1. Out-of-bounds UID reference inside NSKeyedArchiver bplist
    oob_bplist = plistlib.dumps(
        {
            "$top": {"root": plistlib.UID(99)},
            "$objects": ["$null"],
        },
        fmt=plistlib.FMT_BINARY,
    )
    monkeypatch.setattr(
        ds,
        "SCDynamicStoreCopyValue",
        lambda _s, _k: {"CHANNEL": 36, "CachedScanRecord": oob_bplist},
    )
    out = ds.read_current_identity("en0")
    assert out.bssid is None
    assert out.ssid is None
    assert out.channel == 36

    # 2. SCDynamicStoreCopyValue raising RuntimeError fails soft
    def _boom(_s, _k):
        raise RuntimeError("configd IPC disconnected")

    monkeypatch.setattr(ds, "SCDynamicStoreCopyValue", _boom)
    assert ds.read_current_identity("en0") == ds.CachedAssociation(
        bssid=None, ssid=None, channel=None
    )
    assert ds.read_ipv4_and_router("en0") == (None, None)


def test_read_ipv4_and_router_interface_vs_global_fallback(monkeypatch):
    """`read_ipv4_and_router` prefers interface Router when present and falls
    back to `State:/Network/Global/IPv4` when the per-interface dict omits Router."""
    monkeypatch.setattr(ds, "_CACHED_STORE", None)
    calls = {"create": 0}

    def _create(*_a):
        calls["create"] += 1
        return object()

    monkeypatch.setattr(ds, "SCDynamicStoreCreate", _create)
    store_data = {
        "State:/Network/Interface/en0/IPv4": {"Addresses": ["10.20.30.40"]},
        "State:/Network/Global/IPv4": {"Router": "10.20.30.1"},
    }
    monkeypatch.setattr(ds, "SCDynamicStoreCopyValue", lambda _s, k: store_data.get(k))

    assert ds.read_ipv4_and_router("en0") == ("10.20.30.40", "10.20.30.1")
    # Subsequent call reuses cached SCDynamicStore session without recreating.
    assert ds.read_ipv4_and_router("en0") == ("10.20.30.40", "10.20.30.1")
    assert calls["create"] == 1

    # Interface-level Router takes priority over Global Router.
    store_data["State:/Network/Interface/en0/IPv4"]["Router"] = "10.20.30.254"
    assert ds.read_ipv4_and_router("en0") == ("10.20.30.40", "10.20.30.254")
    monkeypatch.setattr(ds, "_CACHED_STORE", None)
