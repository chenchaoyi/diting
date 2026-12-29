"""Terminal, Markdown, and JSON renderers for analyzed reports."""

from __future__ import annotations

from typing import Any

from .. import i18n
from ..i18n import pad_cells, t
from .anonymize import Anonymizer
from .heuristics import _category_label, _format_duration, _scaled_loss_pct
from .models import (
    _CONCENTRATION_HOURS,
    DailyCount,
    DwellSummary,
    HourlyRhythm,
    NetworkAggregate,
    PopulationSummary,
    Report,
    TopContributors,
)

def _format_perm_status(val: Any, zh: bool) -> str:
    s = str(val)
    if not zh:
        return s
    return {
        "granted": "已授权",
        "authorized": "已授权",
        "denied": "未授权",
        "restricted": "受限",
        "not_determined": "等待中",
        "unknown": "未知",
    }.get(s, s)


def _coverage_verdict(
    signal: str,
    zh: bool,
    *,
    permissions: dict[str, Any] | None = None,
) -> str:
    """Short interpretation for an active monitor that produced 0 events —
    the 'monitored & quiet' reading. Empty for signals without one."""
    if signal == "ble" and isinstance(permissions, dict):
        bt = permissions.get("bluetooth")
        if bt in ("denied", "restricted", "not_determined"):
            return "需要蓝牙权限" if zh else "permission required"
    table = {
        "latency": ("已探测，链路稳定" if zh else "probed, link stable"),
        "rf_stir": ("环境静止" if zh else "static environment"),
        "wifi": ("单 AP，无漫游" if zh else "single AP, no roam"),
        "ble": ("未见设备" if zh else "none seen"),
        "lan": ("无主机变化" if zh else "no host changes"),
    }
    return table.get(signal, "")


def _observability_lines(
    report: Report, *, zh: bool, markdown: bool,
) -> list[str]:
    """Lines for the three observability sections (coverage / connection
    quality / neighbors), shared by render() and render_markdown(). Each
    section is emitted only when its summary is present."""
    out: list[str] = []

    def _head(title: str) -> None:
        out.append("")
        if markdown:
            out.append(f"## {title}")
            out.append("")
        else:
            out.append(title)
            out.append("-" * 60)

    def _row(text: str) -> None:
        out.append(f"- {text}" if markdown else f"  {text}")

    cov = report.coverage
    if cov is not None:
        _head("监听覆盖" if zh else "Monitoring coverage")
        for signal, info in cov.monitors.items():
            if not isinstance(info, dict):
                continue
            n = cov.signal_events.get(signal, 0)
            if not info.get("active"):
                _row(f"{signal}: " + ("未监听" if zh else "not observed"))
                continue
            ev = "事件" if zh else "events"
            line = f"{signal}: " + ("监听中" if zh else "monitored") + f" · {n} {ev}"
            if n == 0:
                v = _coverage_verdict(signal, zh, permissions=cov.permissions)
                if v:
                    line += f" → {v}"
            _row(line)
        loc = cov.permissions.get("location")
        if loc:
            _row(
                ("位置权限：" if zh else "location permission: ")
                + _format_perm_status(loc, zh)
            )
        bt = cov.permissions.get("bluetooth")
        if bt:
            _row(
                ("蓝牙权限：" if zh else "bluetooth permission: ")
                + _format_perm_status(bt, zh)
            )

    cq = report.connection_quality
    if cq is not None and cq.rssi_p50 is not None:
        _head("连接质量" if zh else "Connection quality")
        parts: list[str] = []
        rng = (
            f"（{cq.rssi_min}…{cq.rssi_max}）" if zh
            else f"({cq.rssi_min}…{cq.rssi_max})"
        )
        parts.append(f"RSSI p50 {cq.rssi_p50} dBm {rng}")
        if cq.snr_p50 is not None:
            parts.append(f"SNR {cq.snr_p50} dB")
        if cq.channel is not None:
            ch = ("信道 " if zh else "ch ") + str(cq.channel)
            if cq.channel_band:
                ch += f" / {cq.channel_band}"
            parts.append(ch)
        if cq.phy_mode:
            parts.append(cq.phy_mode)
        if cq.security:
            parts.append(cq.security)
        tail = (
            f"（{cq.samples} 个样本）" if zh else f"({cq.samples} samples)"
        )
        _row(" · ".join(parts) + "  " + tail)

    nb = report.neighbors
    if nb is not None and nb.neighbor_count is not None:
        _head("邻居" if zh else "Neighbors")
        if zh:
            line = f"{nb.neighbor_count} 个 BSSID 可见"
            if nb.co_channel_count is not None:
                line += f" · {nb.co_channel_count} 个同信道"
                if nb.current_channel is not None:
                    line += f"（信道 {nb.current_channel}）"
        else:
            line = f"{nb.neighbor_count} BSSIDs visible"
            if nb.co_channel_count is not None:
                line += f" · {nb.co_channel_count} co-channel"
                if nb.current_channel is not None:
                    line += f" (channel {nb.current_channel})"
        _row(line)

    return out


def render_markdown(
    report: Report,
    *,
    anonymizer: "Anonymizer | None" = None,
) -> str:
    """Markdown rendition of the report, intended for LLM consumption.

    Mirrors the terminal `render()` content but uses Markdown
    headings, fenced code blocks for ASCII charts, and tables for
    ranked data so an LLM can navigate sections cleanly.

    When `anonymizer` is non-None, identifying fields are replaced
    with stable handles before being written to the Markdown
    output. The handle-↔-original mapping does NOT appear in the
    Markdown — only the CLI prints it to stdout (see the
    `## Anonymization` placeholder).
    """
    a = anonymizer
    zh = i18n.get_lang() == i18n.ZH
    def ax(kind: str, value: str | None) -> str:
        if a is None or value is None:
            return value or ""
        return a.map(kind, value) or ""

    lines: list[str] = []
    lines.append("# diting 分析报告" if zh else "# diting analysis report")
    lines.append("")
    # Scene line surfaces the environment the JSONL was captured in.
    # Always rendered (single or multi-session). Pre-scene-aware
    # captures show `unknown (pre-scene-aware capture)`.
    lines.append(f"**{'场景' if zh else 'Scene'}：** {scene_summary(report)}"
                 if zh else f"**Scene:** {scene_summary(report)}")
    lines.append("")
    enable_cross = (
        len(report.source_paths) > 1 or report.since is not None
    )
    # Cross-session BLOCKS also render for a single long log (hour_of_day
    # non-empty ⇔ the analyser's temporal gate fired).
    show_temporal_blocks = enable_cross or bool(report.hour_of_day)

    # ---- Scope
    if enable_cross:
        if report.span_start and report.span_end:
            span_days = (report.span_end - report.span_start).days
            span_str = (
                f"{report.span_start.date().isoformat()} → "
                f"{report.span_end.date().isoformat()} ({span_days} days)"
            )
        else:
            span_str = "(no events)"
        since_str = (
            _format_duration(report.since.total_seconds())
            if report.since is not None else "none"
        )
        if zh:
            lines.append(
                f"**范围：** {len(report.source_paths) or 1} 个文件 · "
                f"{span_str} · `--since {since_str}`",
            )
        else:
            lines.append(
                f"**Scope:** {len(report.source_paths) or 1} files · "
                f"{span_str} · `--since {since_str}`",
            )
        lines.append("")

    # ---- Counts
    if report.counts_by_type:
        lines.append("## 按类型统计的事件总数" if zh else "## Total events by type")
        lines.append("")
        lines.append("| 类型 | 数量 |" if zh else "| Type | Count |")
        lines.append("|---|---:|")
        for k, v in sorted(report.counts_by_type.items()):
            lines.append(f"| `{k}` | {v} |")
        lines.append(f"| **合计** | **{report.total_events}** |" if zh
                     else f"| **total** | **{report.total_events}** |")
        lines.append("")

    # ---- Connection summary
    if report.associations:
        ssid, bssid = report.associations[-1]
        lines.append("## 最近一次关联" if zh else "## Latest association")
        lines.append("")
        lines.append(
            f"- SSID: `{ax('ssid', ssid) or '?'}`"
        )
        lines.append(
            f"- BSSID: `{ax('bssid', bssid) or '?'}`"
        )
        lines.append("")

    # ---- Heuristic insights
    if report.insights:
        lines.append("## 逐会话启发式洞察" if zh else "## Per-session heuristic insights")
        lines.append("")
        for ins in report.insights:
            title = a.scrub_text(ins.title) if a is not None else ins.title
            detail = a.scrub_text(ins.detail) if a is not None else ins.detail
            todo = (
                a.scrub_text(ins.todo)
                if (a is not None and ins.todo)
                else ins.todo
            )
            lines.append(f"### {title}")
            lines.append("")
            lines.append(f"**严重度：** {ins.severity}" if zh else f"**Severity:** {ins.severity}")
            lines.append("")
            for line in detail.splitlines() or [""]:
                lines.append(line)
            if todo:
                lines.append("")
                lines.append(f"**待办：** {todo}" if zh else f"**TODO:** {todo}")
            lines.append("")

    # ---- Cross-session blocks
    if show_temporal_blocks and (
        report.ble_population or report.ble_dwell
        or report.hourly_rhythms
    ):
        lines.append("## 时序与人口" if zh else "## Temporal & population")
        lines.append("")
        rh = report.hourly_rhythms.get("ble_device_seen")
        if rh is not None:
            if zh:
                lines.append(
                    f"- **BLE 节律**：峰值 {rh.peak_hour:02d}:00"
                    f"（{rh.peak_count}/小时），谷值 {rh.quiet_hour:02d}:00"
                    f"（{rh.quiet_count}/小时）；最忙的 {_CONCENTRATION_HOURS} "
                    f"小时占了到达的 {int(rh.top_hours_share * 100)}%。"
                )
            else:
                lines.append(
                    f"- **BLE rhythm**: peak {rh.peak_hour:02d}:00 "
                    f"({rh.peak_count}/h), quiet {rh.quiet_hour:02d}:00 "
                    f"({rh.quiet_count}/h); busiest {_CONCENTRATION_HOURS} hours "
                    f"hold {int(rh.top_hours_share * 100)}% of arrivals."
                )
        if report.ble_population is not None:
            p = report.ble_population
            if zh:
                lines.append(
                    f"- **人口**：{p.distinct_devices} 台不同设备"
                    f"（按稳定身份，而非滚动地址）—— {p.residents} 常驻、"
                    f"{p.passersby} 过客、{p.unkeyable_sightings} 次不可定位的出现。"
                )
            else:
                lines.append(
                    f"- **Population**: {p.distinct_devices} distinct devices "
                    f"(by stable identity, not rotating address) — "
                    f"{p.residents} resident, {p.passersby} pass-by, "
                    f"{p.unkeyable_sightings} unkeyable sightings."
                )
        if report.ble_dwell is not None:
            d = report.ble_dwell
            if zh:
                lines.append(
                    f"- **停留**：p50 {_format_duration(d.p50_s)}、p90 "
                    f"{_format_duration(d.p90_s)} —— {d.transient} 短暂 / "
                    f"{d.lingering} 逗留 / {d.resident} 常驻。"
                )
            else:
                lines.append(
                    f"- **Dwell**: p50 {_format_duration(d.p50_s)}, p90 "
                    f"{_format_duration(d.p90_s)} — {d.transient} brief / "
                    f"{d.lingering} lingering / {d.resident} resident."
                )
        lines.append("")

    if show_temporal_blocks and report.hour_of_day:
        lines.append("## 按小时事件分布" if zh else "## Events by hour-of-day")
        lines.append("")
        totals = {
            h: sum(report.hour_of_day[h].values()) for h in range(24)
        }
        lines.append("| 小时 | 合计 | 最多类型 |" if zh else "| Hour | Total | Top type |")
        lines.append("|---:|---:|---|")
        for h in range(24):
            top = (
                max(report.hour_of_day[h].items(), key=lambda kv: kv[1])[0]
                if report.hour_of_day[h] else "—"
            )
            lines.append(f"| {h:02d} | {totals[h]} | `{top}` |")
        lines.append("")

    if show_temporal_blocks and report.day_of_week_x_hour:
        lines.append("## 天 × 小时 热力图（密度）" if zh else "## Day × hour heatmap (density)")
        lines.append("")
        lines.append("```text")
        max_cell = max(
            (max(row) for row in report.day_of_week_x_hour),
            default=0,
        )
        if max_cell > 0:
            names = (("周一","周二","周三","周四","周五","周六","周日") if zh
                     else ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))
            for i, row in enumerate(report.day_of_week_x_hour):
                cells = "".join(
                    _density_char(v, max_cell) for v in row
                )
                lines.append(f"  {names[i]}  {cells}")
            lines.append("       0   6   12  18  23")
        lines.append("```")
        lines.append("")

    if show_temporal_blocks and report.per_network:
        lines.append("## 按事件量排名的网络" if zh else "## Top networks by event volume")
        lines.append("")
        lines.append("| 网络 | 事件 | 明细 |" if zh else "| Network | Events | Breakdown |")
        lines.append("|---|---:|---|")
        for n in report.per_network[:10]:
            if a is not None and n.network_label != "(unknown network)":
                # Rebuild from anonymized parts so both SSID and
                # BSSID get scrubbed, not just one.
                a_ssid = ax("ssid", n.ssid) if n.ssid else None
                a_bssid = ax("bssid", n.bssid) if n.bssid else None
                if a_ssid and a_bssid:
                    label = f"{a_ssid} ({a_bssid})"
                elif a_ssid:
                    label = a_ssid
                elif a_bssid:
                    label = a_bssid
                else:
                    label = n.network_label
            else:
                label = n.network_label
            bd = " · ".join(
                f"{k} {v}" for k, v in sorted(n.counts_by_type.items())
            )
            lines.append(f"| {label} | {n.total} | {bd} |")
        lines.append("")

    if show_temporal_blocks and report.daily_trend:
        lines.append(
            (f"## 每日趋势（{len(report.daily_trend)} 天窗口）" if zh
             else f"## Daily trend ({len(report.daily_trend)}-day window)")
        )
        lines.append("")
        lines.append("```text")
        max_total = max((d.total for d in report.daily_trend), default=0)
        spark = "".join(
            _density_char(d.total, max_total)
            for d in report.daily_trend
        )
        lines.append(f"  {'合计' if zh else 'total'}  {spark}")
        lines.append("```")
        lines.append("")
        lines.append("| 日期 | 合计 | 7 天均值 |" if zh else "| Date | Total | 7-day avg |")
        lines.append("|---|---:|---:|")
        for d in report.daily_trend:
            lines.append(
                f"| {d.date} | {d.total} | {d.rolling_7d_avg:.1f} |"
            )
        lines.append("")

    if show_temporal_blocks and report.top_contributors is not None:
        tc = report.top_contributors
        lines.append("## 主要贡献来源" if zh else "## Top contributors")
        lines.append("")
        if tc.bssids:
            lines.append("### BSSID（按 `roam` + `rf_stir` 次数）" if zh
                         else "### BSSIDs (by `roam` + `rf_stir` count)")
            lines.append("")
            lines.append("| BSSID | roam + stir |")
            lines.append("|---|---:|")
            for b in tc.bssids:
                lines.append(
                    f"| `{ax('bssid', b.bssid)}` "
                    f"| {b.roam_count + b.stir_count} |"
                )
            lines.append("")
        if tc.ble_identifiers:
            lines.append("### BLE 设备（按 `ble_device_seen` 次数）" if zh
                         else "### BLE identifiers (by `ble_device_seen` count)")
            lines.append("")
            lines.append("| 标识 | 出现 |" if zh else "| Identifier | Seen |")
            lines.append("|---|---:|")
            for ble in tc.ble_identifiers:
                label = (
                    ax("ble", ble.identifier)
                    if a is not None
                    else ble.label
                )
                lines.append(f"| `{label}` | {ble.seen_count} |")
            lines.append("")
        if tc.lan_hosts:
            lines.append(
                "### LAN 主机（按 `lan_host_dhcp_rotation` 次数）" if zh
                else "### LAN hosts (by `lan_host_dhcp_rotation` count)",
            )
            lines.append("")
            lines.append("| MAC | DHCP 轮换 |" if zh else "| MAC | DHCP rotations |")
            lines.append("|---|---:|")
            for lan in tc.lan_hosts:
                label = (
                    ax("mac", lan.mac) if a is not None else lan.label
                )
                lines.append(f"| `{label}` | {lan.rotation_count} |")
            lines.append("")

    # ---- Observability (coverage / connection quality / neighbors)
    lines.extend(_observability_lines(report, zh=zh, markdown=True))

    # ---- Glossary (always included — LLM benefits regardless of mode)
    lines.append("## 术语表" if zh else "## Glossary")
    lines.append("")
    if zh:
        # Event-type tokens stay verbatim — they're the data's vocabulary.
        lines.append(
            "- `rf_stir` —— RSSI 方差越过阈值；周围 RF 环境在变化。"
            "模式：`co_located`（同一物理 AP 的多个 BSSID 一起 stir —— "
            "多半是真实移动）；`spatial_channel`（单个 BSSID stir、邻居"
            "安静 —— 多半是干扰或客户端硬件怪癖）。"
        )
        lines.append(
            "- `roam` —— 客户端关联的 BSSID 变了。`kind=band_switch` 是"
            "同一物理 AP 的两个射频之间（例如同硬件 2.4 → 5 GHz）；"
            "`kind=inter_ap` 是物理上不同的 AP 之间。"
        )
        lines.append(
            "- `latency_spike` / `loss_burst` —— 网关或 WAN 锚定的 RTT "
            "越过阈值（spike：>200 ms 且 >5× 中位数；burst：最近 5 次"
            "探测丢了 3 次）。"
        )
        lines.append(
            "- `link_state` —— 活动 Wi-Fi 接口上的 `associated` / "
            "`disassociated` 转换。"
        )
        lines.append(
            "- `ble_device_seen` / `ble_device_left` —— 一个 BLE 设备"
            "（广播中或已连接）进入或老化出跟踪状态表。匿名广播按场景执行"
            "驻留门禁（home 5 s / office 15 s / public 30 s / audit 0 s），"
            "同一设备的隐私轮换地址会聚簇合并。"
        )
        lines.append(
            "- `bonjour_service_seen` / `bonjour_service_left` —— 一个 "
            "mDNS 服务实例首次被观察到或被移除。"
        )
        lines.append(
            "- `lan_host_seen` / `lan_host_left` / "
            "`lan_host_dhcp_rotation` —— 一台 LAN 主机（非自身 / 非网关）"
            "在本地 /24 扫描内加入 / 离开 / 换了 IP。"
        )
    else:
        lines.append(
            "- `rf_stir` — RSSI variance crossed a threshold; the "
            "ambient RF environment is moving. Modes: `co_located` "
            "(multiple BSSIDs of the same physical AP both stirred — "
            "likely real motion); `spatial_channel` (one BSSID "
            "stirred, neighbours quiet — likely interference or "
            "client-side hardware quirk)."
        )
        lines.append(
            "- `roam` — the client's associated BSSID changed. "
            "`kind=band_switch` is between two radios of the same "
            "physical AP (e.g. 2.4 → 5 GHz on the same hardware); "
            "`kind=inter_ap` is between physically distinct APs."
        )
        lines.append(
            "- `latency_spike` / `loss_burst` — gateway- or "
            "WAN-anchored RTT exceeded thresholds (>200 ms AND >5× "
            "median for spikes; 3 of last 5 probes lost for bursts)."
        )
        lines.append(
            "- `link_state` — `associated` / `disassociated` "
            "transitions on the active Wi-Fi interface."
        )
        lines.append(
            "- `ble_device_seen` / `ble_device_left` — a BLE device "
            "(advertising OR connected) entered or aged out of the "
            "tracked-state map. Anonymous adverts pass a scene-based "
            "presence gate (home 5 s / office 15 s / public 30 s / "
            "audit 0 s) and rotated addresses fold via the cluster merger."
        )
        lines.append(
            "- `bonjour_service_seen` / `bonjour_service_left` — an "
            "mDNS service-instance was first observed or removed."
        )
        lines.append(
            "- `lan_host_seen` / `lan_host_left` / "
            "`lan_host_dhcp_rotation` — a LAN host (non-self / "
            "non-gateway) joined / departed / changed IP within "
            "the local /24 sweep."
        )
    lines.append("")

    # ---- Anonymization appendix (placeholder)
    if a is not None:
        lines.append("## 匿名化" if zh else "## Anonymization")
        lines.append("")
        if zh:
            lines.append(
                "匿名化已启用。句柄 ↔ 原值的对应表在生成本报告时已打到"
                "你的终端。**请保密那份映射** —— 把它粘进公共 LLM 聊天"
                "就破坏了匿名化的意义。"
            )
        else:
            lines.append(
                "Anonymization is active. The handle ↔ original "
                "mappings were printed to your terminal when this "
                "report was generated. **Keep that mapping private** — "
                "pasting it into a public LLM chat defeats the "
                "anonymization purpose."
            )
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def scene_summary(report: Report) -> str:
    """Short one-line summary of the scene(s) in this report.

    Returns strings like:
    - `home (cli)` — single scene, source named in parens
    - `office (env)` — single scene from env var
    - `2 × home, 1 × office` — multi-scene mix
    - `unknown (pre-scene-aware capture)` — no session_meta found

    Used in the Markdown report header.
    """
    if not report.scenes:
        return t("unknown (pre-scene-aware capture)")
    counts: dict[str, int] = {}
    for s in report.scenes:
        counts[s] = counts.get(s, 0) + 1
    if len(counts) == 1:
        scene = next(iter(counts))
        source = report.scene_sources.get(scene, "default")
        return f"{scene} ({source})"
    # Multi-scene: render in count-descending order, ties by name.
    parts = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ", ".join(f"{n} × {name}" for name, n in parts)


def report_to_dict(
    report: Report,
    *,
    anonymizer: "Anonymizer | None" = None,
) -> dict[str, Any]:
    """Machine-readable view of a Report for `diting analyze --json`.

    Locale-stable English keys (an agent parses keys, never prose),
    mirroring the JSONL wire-format convention. Covers the same data
    the human `render` shows: scope, counts, link timeline, the
    temporal / population / coincidence aggregates, and the insights.
    None-valued aggregates are emitted as null so the shape is stable.
    """
    a = anonymizer

    def _ax(kind: str, val: str | None) -> str | None:
        return a.map(kind, val) if a is not None else val

    def _txt(val: str | None) -> str | None:
        if val is None or a is None:
            return val
        return a.scrub_text(val)

    def _dwell(d: "DwellSummary | None") -> "dict | None":
        if d is None:
            return None
        return {
            "n": d.n, "p50_s": d.p50_s, "p90_s": d.p90_s,
            "transient": d.transient, "lingering": d.lingering,
            "resident": d.resident,
        }

    def _pop(p: "PopulationSummary | None") -> "dict | None":
        if p is None:
            return None
        return {
            "distinct_devices": p.distinct_devices, "residents": p.residents,
            "passersby": p.passersby,
            "unkeyable_sightings": p.unkeyable_sightings,
        }

    def _rhythm(r: HourlyRhythm) -> dict:
        return {
            "peak_hour": r.peak_hour, "peak_count": r.peak_count,
            "quiet_hour": r.quiet_hour, "quiet_count": r.quiet_count,
            "top_hours_share": round(r.top_hours_share, 4),
            "concentrated": r.concentrated, "total": r.total,
        }

    return {
        "span": {
            "start": report.span_start.isoformat() if report.span_start else None,
            "end": report.span_end.isoformat() if report.span_end else None,
        },
        "source_paths": (
            [f"FILE_{i + 1}" for i in range(len(report.source_paths))]
            if a is not None
            else list(report.source_paths)
        ),
        "scenes": list(report.scenes),
        "total_events": report.total_events,
        "counts_by_type": dict(report.counts_by_type),
        "associations": [
            {"ssid": _ax("ssid", s), "bssid": _ax("bssid", b)}
            for s, b in report.associations
        ],
        "roams": report.roams,
        "band_switches": report.band_switches,
        "inter_ap_roams": report.inter_ap_roams,
        "disassociates": report.disassociates,
        "stir": {
            "count": report.stir_count,
            "modes": dict(report.stir_modes),
            "confidences": dict(report.stir_confidences),
            "sigma_p50": report.stir_sigma_p50,
        },
        "latency_spikes": report.latency_spike_count,
        "loss_bursts": {
            "count": report.loss_burst_count,
            "max_pct": report.loss_burst_max_pct,
        },
        "network_changes": [
            {"previous": _ax("ip", p), "new": _ax("ip", n)}
            for p, n in report.network_changes
        ],
        "temporal": {
            "ble_dwell": _dwell(report.ble_dwell),
            "ble_population": _pop(report.ble_population),
            "hourly_rhythms": {
                cat: _rhythm(rh) for cat, rh in report.hourly_rhythms.items()
            },
            "co_peaks": [
                {"hour": h, "categories": list(cats)}
                for h, cats in report.co_peaks
            ],
            "hour_of_day": {
                str(h): dict(b) for h, b in report.hour_of_day.items()
            },
        },
        "insights": [
            {
                "severity": i.severity,
                "title": _txt(i.title),
                "detail": _txt(i.detail),
                "todo": _txt(i.todo),
            }
            for i in report.insights
        ],
        "coverage": (
            {
                "monitors": report.coverage.monitors,
                "permissions": report.coverage.permissions,
                "signal_events": report.coverage.signal_events,
            }
            if report.coverage is not None else None
        ),
        "connection_quality": (
            {
                "ssid": _ax("ssid", report.connection_quality.ssid),
                "bssid": _ax("bssid", report.connection_quality.bssid),
                "security": report.connection_quality.security,
                "channel": report.connection_quality.channel,
                "channel_band": report.connection_quality.channel_band,
                "phy_mode": report.connection_quality.phy_mode,
                "rssi_p50": report.connection_quality.rssi_p50,
                "rssi_min": report.connection_quality.rssi_min,
                "rssi_max": report.connection_quality.rssi_max,
                "snr_p50": report.connection_quality.snr_p50,
                "samples": report.connection_quality.samples,
            }
            if report.connection_quality is not None else None
        ),
        "neighbors": (
            {
                "neighbor_count": report.neighbors.neighbor_count,
                "co_channel_count": report.neighbors.co_channel_count,
                "current_channel": report.neighbors.current_channel,
                "samples": report.neighbors.samples,
            }
            if report.neighbors is not None else None
        ),
    }


def render(
    report: Report,
    *,
    anonymizer: "Anonymizer | None" = None,
) -> str:
    """Format the report as a multi-line string suitable for
    plain stdout. Keeps to ASCII art so it stays grep-friendly
    in pipes; no terminal-specific colour codes.
    """
    a = anonymizer

    def _ax(kind: str, val: str | None) -> str | None:
        return a.map(kind, val) if a is not None else val

    lines: list[str] = []
    if len(report.source_paths) > 1:
        header_path = f"{len(report.source_paths)} files"
    elif a is not None and report.path:
        header_path = "FILE_1"
    else:
        header_path = report.path or "(stdin)"
    lines.append(t("diting analyse {path}", path=header_path))
    lines.append("=" * 60)

    # Scope header (multi-file / --since signal only).
    enable_cross_session = (
        len(report.source_paths) > 1 or report.since is not None
    )
    # The cross-session BLOCKS (hour-of-day, temporal, etc.) also show
    # for a single long log — `hour_of_day` is non-empty exactly when the
    # analyser's temporal gate fired (multi-file / --since / long span).
    show_temporal_blocks = enable_cross_session or bool(report.hour_of_day)
    if enable_cross_session:
        if report.span_start and report.span_end:
            span_days = (report.span_end - report.span_start).days
            span_str = (
                f"{report.span_start.astimezone().date().isoformat()} → "
                f"{report.span_end.astimezone().date().isoformat()} "
                f"({span_days} days)"
            )
        else:
            span_str = "(no events)"
        since_str = (
            _format_duration(report.since.total_seconds())
            if report.since is not None else "none"
        )
        lines.append(t(
            "Scope: {files} files · {span} · --since {since}",
            files=len(report.source_paths) or 1,
            span=span_str,
            since=since_str,
        ))
        lines.append("")

    # Time span
    if report.span_start and report.span_end:
        delta = report.span_end - report.span_start
        local_start = report.span_start.astimezone()
        local_end = report.span_end.astimezone()
        # Drop the end date when it matches the start date (most logs
        # are single-session, short enough that repeating the date
        # reads as noise). Re-include it for multi-day spans where
        # `22:04:21 → 13:01:33` reads ambiguously as same-day even
        # though the duration says 14h 57m.
        end_fmt = (
            "%H:%M:%S" if local_start.date() == local_end.date()
            else "%Y-%m-%d %H:%M:%S"
        )
        lines.append(t(
            "Time range: {start} → {end}  ({duration})",
            start=local_start.strftime("%Y-%m-%d %H:%M:%S"),
            end=local_end.strftime(end_fmt),
            duration=_format_duration(delta.total_seconds()),
        ))
    lines.append(t("Total events: {n}", n=report.total_events))
    if report.counts_by_type:
        for kind, n in sorted(report.counts_by_type.items()):
            lines.append(f"  - {kind}: {n}")
    lines.append("")

    # Connection summary
    if report.associations:
        ssid, bssid = report.associations[-1]
        lines.append(t("Latest association: {ssid} @ {bssid}",
                       ssid=_ax("ssid", ssid) or "?",
                       bssid=_ax("bssid", bssid) or "?"))
    if report.roams:
        lines.append(t(
            "Roam events: {n}  (band switch {b} / inter-AP {i})",
            n=report.roams, b=report.band_switches, i=report.inter_ap_roams,
        ))
    if report.disassociates:
        lines.append(t("Disassociates: {n}", n=report.disassociates))
    lines.append("")

    # RF environment
    if report.stir_count:
        lines.append(t("RF stir events: {n}", n=report.stir_count))
        modes = ", ".join(
            f"{k}={v}" for k, v in sorted(report.stir_modes.items())
        )
        confs = ", ".join(
            f"{k}={v}" for k, v in sorted(report.stir_confidences.items())
        )
        # Label width 13 matches the EN baseline ("confidence:  ")
        # so values still left-align in a cell-aware way after the
        # ZH catalog substitutes "模式：" / "置信度：" / "位置：".
        lines.append("  " + pad_cells(t("modes:"), 13) + modes)
        lines.append("  " + pad_cells(t("confidence:"), 13) + confs)
        if report.stir_sigma_min is not None:
            lines.append(t(
                "  σ range:     {lo} – {hi} dB  (median {p50})",
                lo=f"{report.stir_sigma_min:.1f}",
                hi=f"{report.stir_sigma_max:.1f}",
                p50=f"{report.stir_sigma_p50:.1f}",
            ))
        if len(report.stir_locations) > 1:
            top = sorted(
                report.stir_locations.items(),
                key=lambda kv: kv[1], reverse=True,
            )[:3]
            joined = ", ".join(
                f"{_ax('location', k) or k}({v})" for k, v in top
            )
            lines.append("  " + pad_cells(t("locations:"), 13) + joined)
        lines.append("")

    # Latency / loss
    if report.latency_spike_count or report.loss_burst_count:
        if report.latency_spike_count:
            by = ", ".join(
                f"{k}={v}" for k, v in sorted(report.latency_spike_by_target.items())
            )
            lines.append(t(
                "Latency spikes: {n}  ({by})  peak {peak} ms",
                n=report.latency_spike_count, by=by,
                peak=f"{report.latency_spike_max_rtt:.0f}"
                if report.latency_spike_max_rtt else "?",
            ))
        if report.loss_burst_count:
            scaled = _scaled_loss_pct(report)
            lines.append(t(
                "Loss bursts: {n}  peak {pct}%",
                n=report.loss_burst_count,
                pct=f"{scaled:.0f}" if scaled is not None else "?",
            ))
        lines.append("")

    # Insights
    if report.insights:
        lines.append(t("Insights"))
        lines.append("-" * 60)
        for ins in report.insights:
            marker = {"warn": "[!]", "note": "[*]", "info": "[i]"}.get(
                ins.severity, "[i]",
            )
            title = a.scrub_text(ins.title) if a is not None else ins.title
            detail = a.scrub_text(ins.detail) if a is not None else ins.detail
            todo = (
                a.scrub_text(ins.todo)
                if (a is not None and ins.todo)
                else ins.todo
            )
            lines.append(f"{marker} {title}")
            for line in detail.splitlines() or [""]:
                lines.append(f"    {line}")
            if todo:
                lines.append("    " + t("TODO: ") + todo)
            lines.append("")
    else:
        lines.append(t(
            "No specific insights — the session looks routine. "
            "Re-run with a longer log or a noisier environment for "
            "richer signal."
        ))

    # ---------- cross-session blocks (A2) ----------
    if show_temporal_blocks:
        lines.extend(_render_temporal(report))
        lines.extend(_render_hour_of_day(report.hour_of_day))
        lines.extend(_render_day_x_hour(report.day_of_week_x_hour))
        lines.extend(_render_per_network(report.per_network, anonymizer=a))
        lines.extend(_render_daily_trend(report.daily_trend))
        if report.top_contributors is not None:
            lines.extend(_render_top_contributors(
                report.top_contributors, anonymizer=a,
            ))

    # Observability sections render whenever their data is present —
    # independent of the temporal gate, since coverage / quality / neighbors
    # are valuable on a short single session too.
    lines.extend(_observability_lines(
        report, zh=i18n.get_lang() == i18n.ZH, markdown=False,
    ))

    return "\n".join(lines).rstrip() + "\n"


# ---------- cross-session renderers ----------

_BAR_BLOCKS = "▁▂▃▄▅▆▇█"


def _bar(value: int, max_value: int, width: int = 40) -> str:
    if max_value <= 0:
        return " " * width
    filled = int(value * width / max_value)
    return "█" * filled + " " * (width - filled)


def _density_char(value: int, max_value: int) -> str:
    if value == 0:
        return " "
    if max_value <= 0:
        return " "
    # 8 bins of intensity.
    idx = max(0, min(7, int((value - 1) * 8 / max(max_value, 1))))
    return _BAR_BLOCKS[idx]


def _render_temporal(report: Report) -> list[str]:
    """Compact at-a-glance temporal / population block (the numbers
    behind the temporal insights). Empty when no aggregate is set."""
    pop, dw = report.ble_population, report.ble_dwell
    rh = report.hourly_rhythms.get("ble_device_seen")
    if pop is None and dw is None and rh is None:
        return []
    out = ["", t("Temporal & population"), "-" * 60]
    if rh is not None:
        out.append(t(
            "  BLE rhythm   peak {peak}:00 ({pk}/h) · quiet {quiet}:00 "
            "({qt}/h)",
            peak=rh.peak_hour, pk=rh.peak_count,
            quiet=rh.quiet_hour, qt=rh.quiet_count,
        ))
    if pop is not None:
        out.append(t(
            "  Population   {n} devices · {res} resident · {passers} "
            "pass-by",
            n=pop.distinct_devices, res=pop.residents, passers=pop.passersby,
        ))
    if dw is not None:
        out.append(t(
            "  Dwell        p50 {p50} · p90 {p90} · {trans} brief / "
            "{ling} lingering / {res} resident",
            p50=_format_duration(dw.p50_s), p90=_format_duration(dw.p90_s),
            trans=dw.transient, ling=dw.lingering, res=dw.resident,
        ))
    if report.co_peaks:
        joined = "; ".join(
            f"{h:02d}:00 (" + ", ".join(_category_label(c) for c in cats) + ")"
            for h, cats in report.co_peaks
        )
        out.append(t("  Co-peaks     {joined}", joined=joined))
    return out


def _render_hour_of_day(buckets: dict[int, dict[str, int]]) -> list[str]:
    if not buckets:
        return []
    out: list[str] = []
    out.append("")
    totals = {h: sum(buckets[h].values()) for h in range(24)}
    grand_total = sum(totals.values())
    out.append(t("Events by hour-of-day                  total: {n}",
                 n=grand_total))
    out.append("-" * 60)
    max_total = max(totals.values()) if totals else 0
    for h in range(24):
        bar = _bar(totals[h], max_total, width=30)
        hint = ""
        if buckets[h]:
            top_type = max(buckets[h].items(), key=lambda kv: kv[1])
            hint = f"  ({t('most:')} {top_type[0]})"
        out.append(f"  {h:02d}  {bar}  {totals[h]:>5}{hint}")
    out.append("")
    return out


def _render_day_x_hour(grid: tuple[tuple[int, ...], ...]) -> list[str]:
    if not grid:
        return []
    out: list[str] = []
    max_cell = max((max(row) for row in grid), default=0)
    if max_cell <= 0:
        return []
    out.append(t("Day × hour heatmap (density)"))
    out.append("-" * 60)
    names = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    for i, row in enumerate(grid):
        cells = "".join(_density_char(v, max_cell) for v in row)
        out.append(f"  {pad_cells(t(names[i]), 4)} {cells}")
    out.append("       0   6   12  18  23")
    out.append("")
    return out


def _render_per_network(
    nets: tuple[NetworkAggregate, ...],
    *,
    anonymizer: "Anonymizer | None" = None,
) -> list[str]:
    if not nets:
        return []
    out: list[str] = []
    out.append(t("Top networks by event volume                 (top 10)"))
    out.append("-" * 60)
    for n in nets[:10]:
        if anonymizer is not None and n.network_label != "(unknown network)":
            a_ssid = anonymizer.map("ssid", n.ssid) if n.ssid else None
            a_bssid = anonymizer.map("bssid", n.bssid) if n.bssid else None
            if a_ssid and a_bssid:
                label = f"{a_ssid} ({a_bssid})"
            elif a_ssid:
                label = a_ssid
            elif a_bssid:
                label = a_bssid
            else:
                label = n.network_label
        else:
            label = n.network_label
        # Compact per-type breakdown — only show non-zero buckets.
        bd = " · ".join(
            f"{k} {v}" for k, v in sorted(n.counts_by_type.items())
        )
        out.append(f"  {pad_cells(label, 30)} {n.total:>6} {t('events')}   {bd}")
    out.append("")
    return out


def _render_daily_trend(daily: tuple[DailyCount, ...]) -> list[str]:
    if not daily:
        return []
    out: list[str] = []
    out.append(t(
        "Daily trend ({n}-day window, with 7-day rolling avg)",
        n=len(daily),
    ))
    out.append("-" * 60)
    # Daily-trend sparklines need per-family per-day counts. Recompute
    # from the daily series via a second pass — we don't have the raw
    # events here, just the totals. So show the total sparkline; the
    # per-family detail lives in hour-of-day breakdown.
    max_total = max((d.total for d in daily), default=0)
    spark = "".join(_density_char(d.total, max_total) for d in daily)
    out.append(f"  {t('total')}  {spark}")
    out.append("")
    return out


def _render_top_contributors(
    top: TopContributors,
    *,
    anonymizer: "Anonymizer | None" = None,
) -> list[str]:
    out: list[str] = []
    out.append(t("Top contributors"))
    out.append("-" * 60)
    if top.bssids:
        out.append(t("  BSSID                              roam+stir"))
        for b in top.bssids:
            lbl = (
                anonymizer.map("bssid", b.bssid) or b.label
                if anonymizer is not None else b.label
            )
            out.append(
                f"    {pad_cells(lbl, 32)} "
                f"{b.roam_count + b.stir_count:>6}"
            )
        out.append("")
    if top.ble_identifiers:
        out.append(t("  BLE device                         seen events"))
        for ble in top.ble_identifiers:
            lbl = (
                anonymizer.map("ble", ble.identifier) or ble.label
                if anonymizer is not None else ble.label
            )
            out.append(f"    {pad_cells(lbl, 32)} {ble.seen_count:>6}")
        out.append("")
    if top.lan_hosts:
        out.append(t("  LAN host                           dhcp rotations"))
        for lan in top.lan_hosts:
            lbl = (
                anonymizer.map("mac", lan.mac) or lan.label
                if anonymizer is not None else lan.label
            )
            out.append(f"    {pad_cells(lbl, 32)} {lan.rotation_count:>6}")
        out.append("")
    return out
