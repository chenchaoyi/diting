"""Unit tests for the Tx Rate idle cache in MacOSWiFiBackend.

The backend's `get_connection` reads `iface.transmitRate()` from
CoreWLAN; that value flickers to 0 when the radio is momentarily
idle. The idle cache substitutes the last non-zero observation
on the same (ssid, bssid) so the TUI doesn't render "n/a" on an
otherwise-stable link.

These tests exercise the cache logic without needing CoreWLAN or
pyobjc — the resolver is a pure method.
"""
from __future__ import annotations



def _backend_class():
    """Import MacOSWiFiBackend without triggering pyobjc on non-mac
    runners. pyobjc IS available locally where we ship, so this is
    a straight import in CI as well."""
    from diting.macos_backend import MacOSWiFiBackend
    return MacOSWiFiBackend


def _resolver(monkeypatch):
    """Return a backend instance with the cache attrs initialised
    but no CoreWLAN client (we never touch `_client` from inside
    `_resolve_tx_rate`)."""
    cls = _backend_class()
    inst = cls.__new__(cls)
    inst._last_tx_rate_mbps = None
    inst._last_tx_rate_key = (None, None)
    return inst


def test_tx_rate_idle_cache_substitutes_on_zero_same_ap(monkeypatch):
    """Same (ssid, bssid), first poll returns 144, second poll returns
    0 → the cache substitutes 144 with `idle=True`."""
    b = _resolver(monkeypatch)
    rate, idle = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=144.0,
    )
    assert rate == 144.0
    assert idle is False
    rate, idle = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=None,
    )
    assert rate == 144.0
    assert idle is True


def test_tx_rate_idle_cache_clears_on_bssid_change(monkeypatch):
    """Roam to a new BSSID drops the prior cache so a `n/a` on the new
    AP doesn't surface a stale value from the old AP."""
    b = _resolver(monkeypatch)
    b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=144.0,
    )
    rate, idle = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:89:c7:e3", observed=None,
    )
    assert rate is None
    assert idle is False


def test_tx_rate_idle_cache_clears_on_ssid_change(monkeypatch):
    """Reassociating to a different SSID is also a key change — the
    new association starts with a clean cache."""
    b = _resolver(monkeypatch)
    b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=144.0,
    )
    rate, idle = b._resolve_tx_rate(
        ssid="OtherNet", bssid="40:fe:95:8a:3c:58", observed=None,
    )
    assert rate is None
    assert idle is False


def test_tx_rate_idle_flag_false_on_first_zero_with_no_history(monkeypatch):
    """First-ever poll on a fresh association returns 0 → no cached
    value exists, so the substitute path is NOT taken; the field
    surfaces `None` with `idle=False`. The TUI then renders `n/a`,
    which is the right answer when nothing has ever been observed."""
    b = _resolver(monkeypatch)
    rate, idle = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=None,
    )
    assert rate is None
    assert idle is False


def test_tx_rate_idle_cache_resets_when_subsequent_observation_is_nonzero(
    monkeypatch,
):
    """A non-zero observation always wins over the cache. After
    surfacing a substituted value once, a real reading on the next
    tick clears the idle flag and refreshes the cache."""
    b = _resolver(monkeypatch)
    b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=144.0,
    )
    _, idle1 = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=None,
    )
    assert idle1 is True
    rate, idle2 = b._resolve_tx_rate(
        ssid="tedo_5G", bssid="40:fe:95:8a:3c:58", observed=200.0,
    )
    assert rate == 200.0
    assert idle2 is False


def test_get_connection_preserves_6ghz_band(monkeypatch):
    """CoreWLAN's '6 GHz' band must not be overwritten to '2.4 GHz' when
    SCDynamicStore reports the same channel number (e.g. 6 GHz channel 5)."""
    from diting import _dynamic_store, macos_backend

    class _FakeChan:
        def channelNumber(self):
            return 5

        def channelWidth(self):
            return 3  # 80 MHz

        def channelBand(self):
            return 3  # 6 GHz

    class _FakeIface:
        def wlanChannel(self):
            return _FakeChan()

        def ssid(self):
            return "WiFi6E"

        def bssid(self):
            return "aa:bb:cc:dd:ee:ff"

        def interfaceName(self):
            return "en0"

        def rssiValue(self):
            return -52

        def noiseMeasurement(self):
            return -92

        def transmitRate(self):
            return 1200.0

        def activePHYMode(self):
            return 6

        def security(self):
            return 6

        def countryCode(self):
            return "US"

        def hardwareAddress(self):
            return "11:22:33:44:55:66"

    b = _resolver(monkeypatch)
    monkeypatch.setattr(b, "_interface", lambda: _FakeIface())
    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _iface: _dynamic_store.CachedAssociation(
            bssid="aa:bb:cc:dd:ee:ff", ssid="WiFi6E", channel=5
        ),
    )
    monkeypatch.setattr(macos_backend, "_get_ipv4_address", lambda _i: "192.168.1.10")
    monkeypatch.setattr(macos_backend, "_get_default_router", lambda *_a: "192.168.1.1")

    conn = b.get_connection()
    assert conn is not None
    assert conn.channel == 5
    assert conn.channel_band == "6 GHz"


def test_permission_state_four_tiers_and_post_roam_helper_channel_mismatch(monkeypatch):
    """Exercises all 4 `permission_state()` tiers (`unknown`, `granted` via CoreWLAN,
    `fallback` via SCDynamicStore, `granted` via helper vs `denied`) and ensures
    `_resolve_helper_identity` rejects stale cached BSSID when channel mismatches."""
    from diting import _dynamic_store, _helper

    b = _resolver(monkeypatch)
    b._helper_path = "/fake/diting.app/Contents/MacOS/diting-app"
    b._helper_iface_meta = {}
    b._helper_conn_probe_ts = 0.0

    # Tier 0: interface None or disassociated -> "unknown"
    monkeypatch.setattr(b, "_interface", lambda: None)
    assert b.permission_state() == "unknown"

    class _Chan:
        def __init__(self, num: int):
            self._num = num

        def channelNumber(self):
            return self._num

        def channelWidth(self):
            return 3

        def channelBand(self):
            return 2

    class _Iface:
        def __init__(self, bssid: str | None, ch: int | None):
            self._bssid = bssid
            self._ch = ch

        def wlanChannel(self):
            return _Chan(self._ch) if self._ch is not None else None

        def bssid(self):
            return self._bssid

        def interfaceName(self):
            return "en0"

    # Tier 1: CoreWLAN directly returns BSSID -> "granted"
    monkeypatch.setattr(b, "_interface", lambda: _Iface("aa:bb:cc:dd:ee:01", 36))
    assert b.permission_state() == "granted"

    # Tier 2: CoreWLAN redacted, SCDynamicStore returns BSSID -> "fallback"
    monkeypatch.setattr(b, "_interface", lambda: _Iface(None, 36))
    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _i: _dynamic_store.CachedAssociation(
            bssid="aa:bb:cc:dd:ee:02", ssid="Corp", channel=36
        ),
    )
    assert b.permission_state() == "fallback"

    # Tier 3: Both redacted; helper returns matching channel -> "granted"
    monkeypatch.setattr(
        _dynamic_store,
        "read_current_identity",
        lambda _i: _dynamic_store.CachedAssociation(bssid=None, ssid=None, channel=None),
    )
    monkeypatch.setattr(
        _helper,
        "connection_identity",
        lambda _p: {"ssid": "Corp", "bssid": "AA:BB:CC:DD:EE:03", "channel": 36},
    )
    assert b.permission_state() == "granted"

    # Post-roam channel mismatch within 10s throttle window must NOT return stale BSSID!
    monkeypatch.setattr(b, "_interface", lambda: _Iface(None, 149))
    assert b._resolve_helper_identity(channel=149) == (None, None)
    assert b.permission_state() == "denied"


def test_scan_helper_fallback_to_corewlan_dedups_strongest_rssi_and_group_by_ap_invariants(
    monkeypatch,
):
    """When helper scan returns empty, `MacOSWiFiBackend.scan()` falls back to
    CoreWLAN and deduplicates duplicate BSSIDs keeping strongest RSSI; `_group_by_ap`
    preserves permutation invariance and pins current AP first."""
    import itertools
    from datetime import datetime, timezone

    from diting import _helper
    from diting.models import Connection, ScanResult
    from diting.network import APEntry, NetworkInventory
    from diting.tui.scoring import _group_by_ap

    b = _resolver(monkeypatch)
    b._helper_path = "/fake/diting-app"
    monkeypatch.setattr(_helper, "scan", lambda _p: ([], {"country_code": "CN"}))

    class _Chan:
        def channelNumber(self):
            return 36

        def channelWidth(self):
            return 3

        def channelBand(self):
            return 2

    class _Net:
        def __init__(self, ssid: str, bssid: str, rssi: int):
            self._ssid = ssid
            self._bssid = bssid
            self._rssi = rssi

        def wlanChannel(self):
            return _Chan()

        def ssid(self):
            return self._ssid

        def bssid(self):
            return self._bssid

        def rssiValue(self):
            return self._rssi

        def noiseMeasurement(self):
            return -92

    class _Iface:
        def scanForNetworksWithName_error_(self, _name, _err):
            return (
                [
                    _Net("Home", "AA:BB:CC:00:00:1", -70),
                    _Net("Home", "aa:bb:cc:00:00:01", -51),
                    _Net("Guest", "aa:bb:cc:00:00:02", -63),
                ],
                None,
            )

    monkeypatch.setattr(b, "_interface", lambda: _Iface())
    rows = b.scan()
    assert b._helper_iface_meta == {"country_code": "CN"}
    assert [(r.bssid, r.rssi_dbm) for r in rows] == [
        ("aa:bb:cc:00:00:01", -51),
        ("aa:bb:cc:00:00:02", -63),
    ]

    # Permutation invariance of `_group_by_ap`: current AP always pinned first
    # even when a neighbor AP has a much stronger RSSI.
    ts = datetime.now(timezone.utc)
    inv = NetworkInventory(
        aps=(
            APEntry(name="far-office", mgmt_mac="40:fe:95:00:01:00"),
            APEntry(name="near-lobby", mgmt_mac="40:fe:95:00:02:00"),
        )
    )
    conn = Connection(
        ssid="Corp",
        bssid="40:fe:95:00:01:01",
        rssi_dbm=-78,
        noise_dbm=-92,
        tx_rate_mbps=144.0,
        channel=36,
        channel_width_mhz=80,
        channel_band="5 GHz",
        phy_mode="802.11ax",
        security="WPA2 Enterprise",
        mcs_index=5,
        nss=2,
        timestamp=ts,
    )
    sample = [
        ScanResult(
            ssid="Corp",
            bssid="40:fe:95:00:01:01",
            rssi_dbm=-78,
            noise_dbm=-92,
            channel=36,
            channel_width_mhz=80,
            channel_band="5 GHz",
            phy_mode=None,
            security=None,
            timestamp=ts,
        ),
        ScanResult(
            ssid="Corp",
            bssid="40:fe:95:00:01:04",
            rssi_dbm=-72,
            noise_dbm=-92,
            channel=1,
            channel_width_mhz=20,
            channel_band="2.4 GHz",
            phy_mode=None,
            security=None,
            timestamp=ts,
        ),
        ScanResult(
            ssid="Corp",
            bssid="40:fe:95:00:02:01",
            rssi_dbm=-42,
            noise_dbm=-92,
            channel=149,
            channel_width_mhz=80,
            channel_band="5 GHz",
            phy_mode=None,
            security=None,
            timestamp=ts,
        ),
    ]
    baseline_groups = [
        (g.key, g.is_current, [r.bssid for r in g.rows])
        for g in _group_by_ap(sample, conn.bssid, inv)
    ]
    assert baseline_groups[0][0] == "far-office"
    assert baseline_groups[0][1] is True
    for perm in itertools.permutations(sample):
        got = [
            (g.key, g.is_current, [r.bssid for r in g.rows])
            for g in _group_by_ap(list(perm), conn.bssid, inv)
        ]
        assert got == baseline_groups
