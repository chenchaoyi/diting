"""Pure Wi-Fi link scoring, channel crowding, recommendation, and AP grouping.

Kept free of Textual / Rich widget imports so scoring algorithms stay
fast to import, trivial to unit-test, and reusable outside the TUI.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Connection, ScanResult, normalize_bssid
from ..network import NetworkInventory, band_label, cluster_label


@dataclass(frozen=True, slots=True)
class _APGroup:
    """One physical AP and the BSSIDs we observed it broadcasting."""
    key: str            # inventory name when matched, else cluster_label
    is_current: bool    # whether the user's current connection is in here
    rows: tuple[ScanResult, ...]


def _group_by_ap(
    results: list[ScanResult],
    current_bssid: str | None,
    inv: NetworkInventory,
) -> list[_APGroup]:
    """Bucket scan rows by their physical AP, then sort.

    Within each group rows are sorted by RSSI desc. Groups themselves
    are sorted by the best RSSI in each group, with the group containing
    the user's current connection floated to the top regardless of signal.
    """
    buckets: dict[str, list[ScanResult]] = {}
    for r in results:
        key = inv.resolve(r.bssid)
        if key is None:
            key = cluster_label(r.bssid) if r.bssid else "(redacted)"
        buckets.setdefault(key, []).append(r)
    cur = (current_bssid or "").lower()
    groups: list[_APGroup] = []
    for key, rows in buckets.items():
        rows.sort(
            key=lambda r: r.rssi_dbm if r.rssi_dbm is not None else -200,
            reverse=True,
        )
        is_current = any(r.bssid and r.bssid.lower() == cur for r in rows)
        groups.append(_APGroup(key=key, is_current=is_current, rows=tuple(rows)))
    groups.sort(
        key=lambda g: (
            0 if g.is_current else 1,
            -max(
                (r.rssi_dbm if r.rssi_dbm is not None else -200) for r in g.rows
            ),
        )
    )
    return groups


def _merge_current(
    scan: list[ScanResult], conn: Connection | None
) -> list[ScanResult]:
    """Ensure the scan list includes the currently associated AP with
    Connection-derived values even when CoreWLAN's scan omitted it or
    reported stale channel data."""
    if conn is None or conn.bssid is None:
        return scan
    target = normalize_bssid(conn.bssid)
    synth = ScanResult(
        ssid=conn.ssid,
        bssid=conn.bssid,
        rssi_dbm=conn.rssi_dbm,
        noise_dbm=conn.noise_dbm,
        channel=conn.channel,
        channel_width_mhz=conn.channel_width_mhz,
        channel_band=conn.channel_band,
        phy_mode=conn.phy_mode,
        security=conn.security,
        timestamp=conn.timestamp,
        country_code=conn.country_code,
    )
    out: list[ScanResult] = []
    replaced = False
    for r in scan:
        if r.bssid and normalize_bssid(r.bssid) == target:
            # Preserve Beacon IE fields (802.11r/k/v, BSS load, station count)
            # and fallback country_code/security from the scan row because
            # Connection does not carry Beacon IE fields.
            out.append(ScanResult(
                ssid=conn.ssid if conn.ssid is not None else r.ssid,
                bssid=conn.bssid,
                rssi_dbm=conn.rssi_dbm if conn.rssi_dbm is not None else r.rssi_dbm,
                noise_dbm=conn.noise_dbm if conn.noise_dbm is not None else r.noise_dbm,
                channel=conn.channel if conn.channel is not None else r.channel,
                channel_width_mhz=(
                    conn.channel_width_mhz
                    if conn.channel_width_mhz is not None
                    else r.channel_width_mhz
                ),
                channel_band=(
                    conn.channel_band
                    if conn.channel_band is not None
                    else r.channel_band
                ),
                phy_mode=conn.phy_mode if conn.phy_mode is not None else r.phy_mode,
                security=conn.security if conn.security is not None else r.security,
                timestamp=conn.timestamp,
                country_code=(
                    conn.country_code
                    if conn.country_code is not None
                    else r.country_code
                ),
                bss_load_pct=r.bss_load_pct,
                bss_station_count=r.bss_station_count,
                supports_802_11r=r.supports_802_11r,
                supports_802_11k=r.supports_802_11k,
                supports_802_11v=r.supports_802_11v,
            ))
            replaced = True
        else:
            out.append(r)
    if not replaced:
        return [synth, *out]
    return out


@dataclass(frozen=True, slots=True)
class _LinkScore:
    score: int
    reasons: tuple[str, ...]


_COMPATIBLE_SECURITY_PAIRS: frozenset[frozenset[str]] = frozenset({
    frozenset({"WPA3 Transition", "WPA2 Personal"}),
    frozenset({"WPA3 Transition", "WPA3 Personal"}),
    frozenset({"WPA Personal Mixed", "WPA2 Personal"}),
    frozenset({"WPA Personal Mixed", "WPA Personal"}),
    frozenset({"WPA Enterprise Mixed", "WPA2 Enterprise"}),
    frozenset({"WPA Enterprise Mixed", "WPA Enterprise"}),
    frozenset({"OWE Transition", "OWE"}),
    frozenset({"OWE Transition", "Open"}),
})


def _security_compatible(sec_a: str, sec_b: str) -> bool:
    if sec_a == sec_b:
        return True
    return frozenset({sec_a, sec_b}) in _COMPATIBLE_SECURITY_PAIRS


def _link_score(
    link: Connection | ScanResult,
    results: list[ScanResult],
    *,
    baseline: Connection,
) -> _LinkScore:
    # Reasons vocabulary MUST stay aligned with `_health_line`;
    # see openspec/specs/roam-detection/spec.md for the contract.
    score = 50
    reasons: list[str] = []
    rssi = link.rssi_dbm
    if rssi is None:
        reasons.append("no signal reading")
    elif rssi >= -55:
        score += 30
        reasons.append("strong signal")
    elif rssi >= -67:
        score += 20
        reasons.append("good signal")
    elif rssi >= -75:
        score += 8
        reasons.append("usable signal")
    else:
        score -= 15
        reasons.append("weak signal")

    noise = link.noise_dbm
    if rssi is not None and noise is not None:
        snr = rssi - noise
        if snr >= 35:
            score += 10
        elif snr >= 25:
            score += 5
        else:
            score -= 8
            reasons.append("low SNR")

    band = _band_bucket(link)
    if band == "6G":
        score += 8
        reasons.append("cleaner 6 GHz band")
    elif band == "5G":
        score += 5
        reasons.append("5 GHz")
    elif band == "2.4G":
        score -= 5
        reasons.append("2.4 GHz crowding risk")

    channel_load = _channel_load(
        results, link.channel, exclude_bssid=link.bssid, band=band,
    )
    if channel_load >= 8:
        score -= 10
        reasons.append("busy channel")
    elif channel_load >= 4:
        score -= 5
        reasons.append("some channel sharing")

    if (
        link.security
        and baseline.security
        and not _security_compatible(link.security, baseline.security)
    ):
        score -= 15
        reasons.append("different security")
    elif link.security == "Open":
        score -= 10
        reasons.append("open network")

    return _LinkScore(score=max(0, min(100, score)), reasons=tuple(reasons))


def _best_roam_candidate(
    results: list[ScanResult],
    current: Connection,
    *,
    min_score_gain: int = 10,
) -> tuple[ScanResult, _LinkScore] | None:
    if not current.ssid:
        return None
    current_score = _link_score(current, results, baseline=current)
    cur_bssid = (current.bssid or "").lower()
    candidates = [
        r for r in results
        if r.ssid == current.ssid
        and r.bssid
        and r.bssid.lower() != cur_bssid
    ]
    if not candidates:
        return None
    scored = [(r, _link_score(r, results, baseline=current)) for r in candidates]
    best = max(scored, key=lambda item: item[1].score)
    if best[1].score - current_score.score < min_score_gain:
        return None
    return best


def _score_style(score: int) -> str:
    if score >= 75:
        return "green"
    if score >= 55:
        return "yellow"
    return "red"


def _band_counts(results: list[ScanResult]) -> dict[str, int]:
    counts = {"2.4G": 0, "5G": 0, "6G": 0}
    for r in results:
        band = _band_bucket(r)
        if band in counts:
            counts[band] += 1
    return counts


def _country_codes(results: list[ScanResult]) -> list[str]:
    return sorted({r.country_code.upper() for r in results if r.country_code})


def _band_bucket(r: Connection | ScanResult) -> str | None:
    raw_band = (getattr(r, "channel_band", None) or "").strip().lower()
    # 6 GHz channel numbers (1..233) overlap 2.4 GHz (1..14) and 5 GHz
    # (36..177), so explicit 6 GHz metadata must take precedence over
    # channel-number inference. For 2.4/5 GHz, channel numbers are disjoint
    # and more reliable when callers omit or default channel_band.
    if raw_band in ("6 ghz", "6g", "6ghz"):
        return "6G"
    label = band_label(r.channel)
    if label is not None:
        return label
    if raw_band in ("5 ghz", "5g", "5ghz"):
        return "5G"
    if raw_band in ("2.4 ghz", "2.4g", "2.4ghz"):
        return "2.4G"
    return None


def _current_channel_load(
    results: list[ScanResult], current: Connection | None
) -> int | None:
    if current is None or current.channel is None:
        return None
    return _channel_load(
        results,
        current.channel,
        exclude_bssid=current.bssid,
        band=_band_bucket(current),
    )


def _channel_load(
    results: list[ScanResult],
    channel: int | None,
    *,
    exclude_bssid: str | None = None,
    band: str | None = None,
) -> int:
    if channel is None:
        return 0
    exclude = (exclude_bssid or "").lower()
    total = 0
    for r in results:
        if r.channel != channel:
            continue
        if r.bssid and r.bssid.lower() == exclude:
            continue
        if band is not None:
            r_band = _band_bucket(r)
            if r_band is not None and r_band != band:
                continue
        total += 1
    return total


# Standard IEEE 802.11 5 GHz bonded channel blocks (40 / 80 / 160 MHz).
_5G_BLOCKS_40: tuple[frozenset[int], ...] = (
    frozenset({36, 40}), frozenset({44, 48}),
    frozenset({52, 56}), frozenset({60, 64}),
    frozenset({100, 104}), frozenset({108, 112}),
    frozenset({116, 120}), frozenset({124, 128}),
    frozenset({132, 136}), frozenset({140, 144}),
    frozenset({149, 153}), frozenset({157, 161}),
)
_5G_BLOCKS_80: tuple[frozenset[int], ...] = (
    frozenset({36, 40, 44, 48}),
    frozenset({52, 56, 60, 64}),
    frozenset({100, 104, 108, 112}),
    frozenset({116, 120, 124, 128}),
    frozenset({132, 136, 140, 144}),
    frozenset({149, 153, 157, 161}),
)
_5G_BLOCKS_160: tuple[frozenset[int], ...] = (
    frozenset({36, 40, 44, 48, 52, 56, 60, 64}),
    frozenset({100, 104, 108, 112, 116, 120, 124, 128}),
)


def _occupied_5g_channels(channel: int, width_mhz: int | None) -> frozenset[int]:
    """Return the set of 20 MHz 5 GHz channels overlapped by an AP."""
    if width_mhz == 160:
        for blk in _5G_BLOCKS_160:
            if channel in blk:
                return blk
    if width_mhz == 80:
        for blk in _5G_BLOCKS_80:
            if channel in blk:
                return blk
    if width_mhz == 40:
        for blk in _5G_BLOCKS_40:
            if channel in blk:
                return blk
    return frozenset({channel})


def _recommended_channel(results: list[ScanResult], band: str) -> int | None:
    """Pick a low-observed-load channel from common non-DFS choices.

    Scan-based occupancy (not Apple's private CCA measurement). Stronger APs
    cost more; for 2.4 GHz adjacent channels count, and for 5 GHz bonded
    40/80/160 MHz channel blocks count across all overlapped 20 MHz channels.
    """
    seen = [r for r in results if _band_bucket(r) == band and r.channel is not None]
    if band == "2.4G":
        candidates = [1, 6, 11]
    elif band == "6G":
        visible = sorted({r.channel for r in seen if r.channel is not None})
        candidates = sorted({
            *visible,
            5, 21, 37, 53, 69, 85, 101, 117, 133, 149, 165, 181, 197, 213,
        })
    else:
        visible = sorted({r.channel for r in seen if r.channel is not None})
        candidates = sorted({*visible, 36, 40, 44, 48, 149, 153, 157, 161})
    if not seen:
        return candidates[0] if candidates else None

    def score(ch: int) -> int:
        total = 0
        for r in seen:
            assert r.channel is not None
            if band == "2.4G":
                if abs(r.channel - ch) > 4:
                    continue
            elif band == "5G":
                if ch not in _occupied_5g_channels(r.channel, r.channel_width_mhz):
                    continue
            else:
                if r.channel != ch:
                    continue
            weight = 1
            if r.rssi_dbm is not None:
                if r.rssi_dbm >= -65:
                    weight = 4
                elif r.rssi_dbm >= -75:
                    weight = 2
            total += weight
        return total

    return min(candidates, key=lambda ch: (score(ch), ch))


def _best_same_ssid_candidate(
    results: list[ScanResult],
    current: Connection,
    *,
    threshold_db: int = 15,
) -> tuple[ScanResult, int] | None:
    if not current.ssid or current.rssi_dbm is None:
        return None
    cur_bssid = (current.bssid or "").lower()
    candidates = [
        r for r in results
        if r.ssid == current.ssid
        and r.rssi_dbm is not None
        and not (r.bssid and r.bssid.lower() == cur_bssid)
    ]
    if not candidates:
        return None
    best = max(candidates, key=lambda r: r.rssi_dbm or -200)
    delta = (best.rssi_dbm or -200) - current.rssi_dbm
    if delta < threshold_db:
        return None
    return best, delta
