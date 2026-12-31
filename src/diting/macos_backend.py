"""macOS WiFi backend backed by CoreWLAN (via pyobjc).

Why CoreWLAN and not `wdutil info` / `airport`:
- `wdutil info` redacts BSSID on macOS 14.4+
- the `airport` binary was removed in recent macOS releases
- CoreWLAN is the supported public API and is what System Settings uses

Permissions caveat: BSSID is only returned when the host process (Terminal /
iTerm) has been granted Location Services permission. Without it, all other
fields still work and `bssid` comes back as None — the UI surfaces this.
"""

import ipaddress
import subprocess
import time
from datetime import datetime

from CoreWLAN import CWWiFiClient

from . import _dynamic_store, _helper
from .backend import AssociateResult, PermissionState, WiFiBackend
from .models import Connection, ScanResult, normalize_bssid
from .sanitize import sanitize_text

# CoreWLAN enums → human strings. Values mirror the CoreWLAN headers; we
# look them up by integer rather than importing constants so a future macOS
# release that adds, e.g., 802.11be just falls through to None instead of
# crashing the import.
_PHY_MODE = {
    0: None,        # CWPHYModeNone
    1: "802.11a",
    2: "802.11b",
    3: "802.11g",
    4: "802.11n",
    5: "802.11ac",
    6: "802.11ax",
    7: "802.11be",
}

_BAND = {
    0: None,        # CWChannelBandUnknown
    1: "2.4 GHz",
    2: "5 GHz",
    3: "6 GHz",
}

_WIDTH_MHZ = {
    0: None,        # CWChannelWidthUnknown
    1: 20,
    2: 40,
    3: 80,
    4: 160,
}

_SECURITY = {
    -1: None,       # CWSecurityUnknown
    0: "Open",      # None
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


def _maybe_int(value):
    """CoreWLAN returns 0 for several fields when no measurement is
    available; treat those as None so the UI can show 'n/a'."""
    if value is None:
        return None
    v = int(value)
    return v if v != 0 else None


def _maybe_float(value):
    if value is None:
        return None
    v = float(value)
    return v if v != 0.0 else None


def _channel_fields(channel):
    if channel is None:
        return None, None, None
    return (
        int(channel.channelNumber()) or None,
        _WIDTH_MHZ.get(int(channel.channelWidth())),
        _BAND.get(int(channel.channelBand())),
    )


def _safe_call(obj, name: str):
    """Call a possibly-undocumented Obj-C method, returning None on miss."""
    fn = getattr(obj, name, None)
    if fn is None or not callable(fn):
        return None
    try:
        return fn()
    except Exception:
        return None


def _get_ipv4_address(iface_name: str) -> str | None:
    """Return the interface's IPv4 address via SCDynamicStore (zero forks),
    falling back to `ipconfig getifaddr <iface>` if unavailable."""
    if not iface_name:
        return None
    try:
        ipv4, _router = _dynamic_store.read_ipv4_and_router(iface_name)
        if ipv4:
            return ipv4
    except Exception:
        pass
    try:
        proc = subprocess.run(
            ["/usr/sbin/ipconfig", "getifaddr", iface_name],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return proc.stdout.strip() or None


def _get_default_router(iface_name: str = "") -> str | None:
    """Return the default IPv4 router via SCDynamicStore (zero forks),
    falling back to `netstat -rn -f inet` if unavailable."""
    try:
        _ipv4, router = _dynamic_store.read_ipv4_and_router(iface_name)
        if router:
            return router
    except Exception:
        pass
    try:
        proc = subprocess.run(
            ["/usr/sbin/netstat", "-rn", "-f", "inet"],
            capture_output=True, text=True, timeout=2.0, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    for line in proc.stdout.splitlines():
        parts = line.split()
        if parts and parts[0] == "default" and len(parts) >= 2:
            candidate = parts[1]
            try:
                ipaddress.IPv4Address(candidate)
            except ValueError:
                continue
            return candidate
    return None


def _get_ipv4_and_router(iface_name: str) -> tuple[str | None, str | None]:
    """Fetch IPv4 address and default router with a single SCDynamicStore read.

    Falls back to calling `_get_ipv4_address` / `_get_default_router` when
    either helper is monkeypatched in tests or when SCDynamicStore returned
    None for one of the two fields.
    """
    if (
        _get_ipv4_address is not _ORIG_GET_IPV4_ADDRESS
        or _get_default_router is not _ORIG_GET_DEFAULT_ROUTER
    ):
        return _get_ipv4_address(iface_name), _get_default_router(iface_name)
    ipv4: str | None = None
    router: str | None = None
    try:
        ipv4, router = _dynamic_store.read_ipv4_and_router(iface_name)
    except Exception:
        pass
    if not ipv4 and iface_name:
        try:
            proc = subprocess.run(
                ["/usr/sbin/ipconfig", "getifaddr", iface_name],
                capture_output=True, text=True, timeout=2.0, check=False,
            )
            ipv4 = proc.stdout.strip() or None
        except (FileNotFoundError, subprocess.TimeoutExpired):
            ipv4 = None
    if not router:
        try:
            proc = subprocess.run(
                ["/usr/sbin/netstat", "-rn", "-f", "inet"],
                capture_output=True, text=True, timeout=2.0, check=False,
            )
            for line in proc.stdout.splitlines():
                parts = line.split()
                if parts and parts[0] == "default" and len(parts) >= 2:
                    candidate = parts[1]
                    try:
                        ipaddress.IPv4Address(candidate)
                    except ValueError:
                        continue
                    router = candidate
                    break
        except (FileNotFoundError, subprocess.TimeoutExpired):
            router = None
    return ipv4, router


_ORIG_GET_IPV4_ADDRESS = _get_ipv4_address
_ORIG_GET_DEFAULT_ROUTER = _get_default_router


def _band_from_channel_number(ch: int) -> str | None:
    """Infer the band label from a channel number.

    Used when channel comes from CachedScanRecord (which has no band
    field). 6 GHz overlaps with 2.4 GHz channel numbers (1..233 vs
    1..14), so this can be wrong if the AP is on 6 GHz channel 1; v0.1
    accepts that ambiguity (most home gear is still 2.4/5 only).
    """
    if 1 <= ch <= 14:
        return "2.4 GHz"
    if 32 <= ch <= 177:
        return "5 GHz"
    return None


class MacOSWiFiBackend(WiFiBackend):
    name = "macOS CoreWLAN"

    def __init__(self) -> None:
        self._client = CWWiFiClient.sharedWiFiClient()
        # Resolved once at construction; if the user installs / removes
        # the helper later, they restart diting. Avoids a stat() on
        # every scan tick.
        self._helper_path: str | None = _helper.find_helper()
        # Interface metadata last seen from a successful helper scan or
        # `connection` probe (ssid, bssid, channel, country_code,
        # hardware_address). Lets get_connection() surface fields that are
        # TCC-redacted in the Python process but visible to the helper bundle.
        self._helper_iface_meta: dict = {}
        self._helper_conn_probe_ts: float = 0.0
        # Last non-zero `transmitRate()` observed for the current
        # association, scoped to the (ssid, bssid) pair. When the
        # next poll on the same association reports 0, the backend
        # substitutes this cached value and flags `tx_rate_idle=True`
        # so the TUI can render "144.0 Mbps (idle) / 867 Mbps" rather
        # than flickering to "n/a" when the radio happens to be idle
        # mid-poll. The cache is invalidated on (ssid, bssid) change.
        self._last_tx_rate_mbps: float | None = None
        self._last_tx_rate_key: tuple[str | None, str | None] = (None, None)

    def _interface(self):
        return self._client.interface()

    def get_connection(self) -> Connection | None:
        iface = self._interface()
        if iface is None:
            return None
        if _safe_call(iface, "powerOn") is False:
            return None
        channel = iface.wlanChannel()
        if channel is None:
            return None
        ch_num, ch_width, ch_band = _channel_fields(channel)
        ssid = iface.ssid()
        bssid = iface.bssid()
        # Always consult SCDynamicStore. Two reasons:
        #   1. ssid/bssid are TCC-redacted to None for unprivileged
        #      processes; the CachedScanRecord side-channel still has
        #      them.
        #   2. wlanChannel().channelNumber follows the radio's *current*
        #      tune, which momentarily moves to scan targets during
        #      macOS background scans, even when the user has Location
        #      Services granted. CachedScanRecord.CHANNEL describes the
        #      AP itself and is stable regardless of our radio's state.
        # The dynamic-store read is microseconds, so doing it on every
        # 1 Hz tick is negligible.
        cached = _dynamic_store.read_current_identity(iface.interfaceName())
        raw_ssid = ssid or cached.ssid
        ssid = (sanitize_text(raw_ssid) or None) if raw_ssid else None
        # Normalize whichever source won: CoreWLAN's iface.bssid() is
        # padded in practice, but the canonical spelling is enforced
        # here so every consumer compares one identity.
        bssid = normalize_bssid(bssid or cached.bssid)
        if cached.channel is not None:
            prev_ch_num = ch_num
            ch_num = cached.channel
            # Preserve an explicit CoreWLAN band (especially "6 GHz", whose
            # channel numbers 1..233 overlap 2.4/5 GHz) when the channel
            # number matches; only infer from channel number when absent or
            # when CachedScanRecord overrides a mid-scan channel hop.
            if ch_band is None or cached.channel != prev_ch_num:
                ch_band = _band_from_channel_number(cached.channel)
        if ssid is None and bssid is None:
            h_ssid, h_bssid = self._resolve_helper_identity(channel=ch_num)
            if h_ssid is not None:
                ssid = h_ssid
            if h_bssid is not None:
                bssid = h_bssid
        # MCS index and spatial-stream count are private CoreWLAN
        # methods (mcsIndex / numberOfSpatialStreams). They are not in
        # the public docs but exist as ObjC selectors and back the
        # macOS WiFi panel's display, so we use them. Wrapped in
        # getattr() so a future macOS that drops the method degrades
        # to None instead of crashing the backend.
        mcs = _safe_call(iface, "mcsIndex")
        nss = _safe_call(iface, "numberOfSpatialStreams")
        max_link = _safe_call(iface, "maximumLinkSpeed")
        obs_tx = _maybe_float(iface.transmitRate())
        rssi_dbm = _maybe_int(iface.rssiValue())
        phy_raw_val = _safe_call(iface, "activePHYMode")
        phy_raw = int(phy_raw_val) if phy_raw_val is not None else 0
        iface_name = iface.interfaceName() or ""
        ip_address, router_ip = _get_ipv4_and_router(iface_name)
        # Apple Silicon CoreWLAN keeps `wlanChannel()` non-None on an idle
        # AWDL/scan channel when unassociated (`activePHYMode == 0`, `rssi == 0`,
        # `txRate == 0`, no SSID/BSSID, no IPv4/router). TCC-redacted associated
        # links retain non-zero RSSI, active PHY, Tx rate, or IPv4 routing.
        if (
            ssid is None
            and bssid is None
            and rssi_dbm is None
            and phy_raw == 0
            and obs_tx is None
            and ip_address is None
            and router_ip is None
        ):
            return None
        tx_rate_mbps, tx_rate_idle = self._resolve_tx_rate(
            ssid=ssid, bssid=bssid,
            observed=obs_tx,
        )
        return Connection(
            ssid=ssid,
            bssid=bssid,
            rssi_dbm=rssi_dbm,
            noise_dbm=_maybe_int(iface.noiseMeasurement()),
            tx_rate_mbps=tx_rate_mbps,
            tx_rate_idle=tx_rate_idle,
            channel=ch_num,
            channel_width_mhz=ch_width,
            channel_band=ch_band,
            phy_mode=_PHY_MODE.get(phy_raw),
            security=_SECURITY.get(int(_safe_call(iface, "security") or 0)),
            mcs_index=_maybe_int(mcs),
            nss=_maybe_int(nss),
            timestamp=datetime.now().astimezone(),
            interface_mac=iface.hardwareAddress() or None,
            # CoreWLAN.countryCode is TCC-redacted in unprivileged
            # processes; the helper sees it. Cache the last value the
            # helper reported (refreshed on every scan) so the field
            # is available across the 1 Hz connection-poll cadence.
            country_code=(
                iface.countryCode()
                or self._helper_iface_meta.get("country_code")
                or None
            ),
            ip_address=ip_address,
            router_ip=router_ip,
            max_link_speed_mbps=_maybe_int(max_link),
        )

    def _resolve_tx_rate(
        self, *, ssid: str | None, bssid: str | None,
        observed: float | None,
    ) -> tuple[float | None, bool]:
        # See wifi-scanning spec, "MacOSWiFiBackend SHALL cache the
        # last non-zero tx_rate_mbps per association". The cache is
        # keyed by (ssid, bssid); a roam invalidates it. On the same
        # association, an observed zero substitutes in the cached
        # value with tx_rate_idle=True so the Connection panel can
        # render "(idle)" instead of flickering to "n/a".
        key = (ssid, bssid)
        if key != self._last_tx_rate_key:
            self._last_tx_rate_key = key
            self._last_tx_rate_mbps = observed if observed else None
            return observed, False
        if observed:
            self._last_tx_rate_mbps = observed
            return observed, False
        if self._last_tx_rate_mbps is not None:
            return self._last_tx_rate_mbps, True
        return None, False

    def force_reroam(self) -> bool:
        """Cycle WiFi power so macOS re-associates with the strongest
        BSSID for the currently saved SSID, the same path the user
        gets by toggling the WiFi menu icon off then on.

        We do not use `iface.disassociate()`: it tears down the link
        but does not always trigger auto-rejoin on Enterprise / 802.1X
        networks (no Keychain unlock prompt fires, the OS sees a clean
        manual disconnect, and you sit there disconnected). Power-
        cycling the radio goes through the full Network Manager flow
        — auto-join, EAP / RADIUS handshake, Keychain credential
        lookup — which is exactly what 'click WiFi menu, click my SSID'
        ends up doing.

        Returns True if both setPower calls were issued; the caller
        should not assume the link is already back up — re-association
        takes 2-5 seconds for personal, longer for Enterprise.
        """
        iface = self._interface()
        if iface is None:
            return False
        iface.setPower_error_(False, None)
        # Brief pause so the OS commits the off state before we flip
        # back. ~0.3 s is empirically enough; faster cycles sometimes
        # collapse into a no-op.
        time.sleep(0.3)
        iface.setPower_error_(True, None)
        return True

    def associate(
        self, ssid: str, *, bssid: str | None = None
    ) -> AssociateResult:
        """Associate to a specific SSID via the helper subprocess.

        Mirror of `force_reroam`'s "TUI uses getattr-with-default"
        pattern: the method only exists when a helper bundle is
        installed (the helper owns the CoreLocation grant CoreWLAN
        needs for an unredacted scan + association). Without it we
        cannot guarantee the network resolves at all, so we degrade
        loudly via `unknown` rather than guessing.

        We deliberately do NOT call `iface.disassociate()` first.
        `CWInterface.associate(toNetwork:password:error:)` (inside
        the helper) drives the L2 transition itself — the deauth
        frame goes out as part of the new auth+assoc burst, which
        is the minimum-window path. Calling disassociate first adds
        latency and (per the `force_reroam` comment) can hang on
        802.1X.
        """
        if self._helper_path is None:
            return AssociateResult(
                ok=False,
                error_code="unknown",
                error_message="helper not installed",
            )
        return _helper.associate(self._helper_path, ssid, bssid=bssid)

    def _resolve_helper_identity(
        self, *, channel: int | None,
    ) -> tuple[str | None, str | None]:
        """Return `(ssid, bssid)` from the TCC-granted helper when in-process
        CoreWLAN and SCDynamicStore are both redacted.

        Reuses `self._helper_iface_meta` refreshed by every `scan()` tick; if
        the cache is empty or disagrees on channel (e.g. one-shot `diting
        status` or a fresh roam), probes `diting-tianer connection` at most
        once per 10 s.
        """
        meta = getattr(self, "_helper_iface_meta", None)
        if not isinstance(meta, dict):
            meta = {}
            self._helper_iface_meta = meta
        cached_ch = meta.get("channel")
        stale = (
            not meta.get("bssid")
            or (
                cached_ch is not None
                and channel is not None
                and cached_ch != channel
            )
        )
        helper_path = getattr(self, "_helper_path", None)
        if stale and helper_path:
            now_mono = time.monotonic()
            last_probe = getattr(self, "_helper_conn_probe_ts", 0.0)
            if last_probe == 0.0 or (now_mono - last_probe) >= 10.0:
                self._helper_conn_probe_ts = now_mono
                fresh = _helper.connection_identity(helper_path)
                if fresh:
                    meta.update(fresh)
                    cached_ch = meta.get("channel")
        if (
            cached_ch is not None
            and channel is not None
            and cached_ch != channel
        ):
            return None, None
        raw_ssid = meta.get("ssid")
        ssid = (sanitize_text(raw_ssid) or None) if isinstance(raw_ssid, str) and raw_ssid else None
        bssid = normalize_bssid(meta.get("bssid"))
        return ssid, bssid

    def permission_state(self) -> PermissionState:
        # Infer effective Location Services visibility:
        #   CoreWLAN returns BSSID             -> "granted"
        #   CoreWLAN redacted, SCDynamicStore  -> "fallback"
        #   Helper bundle returns BSSID        -> "granted"
        #   All redacted                       -> "denied"
        iface = self._interface()
        if iface is None or _safe_call(iface, "powerOn") is False or iface.wlanChannel() is None:
            return "unknown"
        if iface.bssid():
            return "granted"
        cached = _dynamic_store.read_current_identity(iface.interfaceName())
        if cached.bssid:
            return "fallback"
        ch_num, _, _ = _channel_fields(iface.wlanChannel())
        _h_ssid, h_bssid = self._resolve_helper_identity(channel=ch_num)
        return "granted" if h_bssid else "denied"

    @staticmethod
    def _networks_to_scan_results(networks) -> list[ScanResult]:
        ts = datetime.now().astimezone()
        out: list[ScanResult] = []
        for net in networks:
            ch_num, ch_width, ch_band = _channel_fields(net.wlanChannel())
            bssid = net.bssid()
            if isinstance(bssid, str):
                bssid = normalize_bssid(bssid) or None
            raw_ssid = net.ssid()
            out.append(
                ScanResult(
                    ssid=(sanitize_text(raw_ssid) or None) if raw_ssid else None,
                    bssid=bssid,
                    rssi_dbm=_maybe_int(net.rssiValue()),
                    noise_dbm=_maybe_int(net.noiseMeasurement()),
                    channel=ch_num,
                    channel_width_mhz=ch_width,
                    channel_band=ch_band,
                    phy_mode=None,  # CWNetwork has no activePHYMode
                    security=None,  # CWNetwork.security is a different enum domain; defer
                    timestamp=ts,
                )
            )
        return _helper._dedup_by_bssid(out)

    def get_scan_results(self) -> list[ScanResult]:
        """Non-blocking read of CoreWLAN's cached scan results for startup
        scene classification (dense-BSSID office detection). Never blocks
        on an active radio scan or helper subprocess."""
        iface = self._interface()
        if iface is None:
            return []
        try:
            cached = iface.cachedScanResults()
        except Exception:
            return []
        if not cached:
            return []
        return self._networks_to_scan_results(cached)

    def scan(self) -> list[ScanResult]:
        # Helper-first: if diting.app is installed it owns
        # the Location Services grant and returns unredacted SSID /
        # BSSID. Empty result (helper not installed, or installed but
        # crashed) falls through to direct CoreWLAN, which still yields
        # RSSI / channel even when identity is redacted.
        if self._helper_path is not None:
            results, meta = _helper.scan(self._helper_path)
            if meta:
                self._helper_iface_meta = meta
            if results:
                return results
        iface = self._interface()
        if iface is None:
            return []
        result, error = iface.scanForNetworksWithName_error_(None, None)
        if error is not None or result is None:
            return []
        return self._networks_to_scan_results(result)
