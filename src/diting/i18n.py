"""Static-at-launch i18n for the diting TUI / CLI.

Contract pinned in ``openspec/specs/i18n/spec.md`` — language
resolution order, ``t()`` lookup, pad_cells / fit_cells column-cell
math, English-keys-in-JSONL invariant, acronym non-translation rule.

Two languages: English (default) and Simplified Chinese. The active
language is decided once at process start and does not change
afterwards — CJK character widths affect column-aligned tables, and
re-laying out the whole TUI mid-session is more risk than value.

Resolution order (first hit wins):

    1. Explicit `--lang {en,zh}` on the CLI
    2. ``DITING_LANG=zh`` environment variable
    3. System locale (``LC_ALL`` / ``LC_MESSAGES`` / ``LANG``) starting
       with ``zh_``
    4. English fallback

Translation API is gettext-style: English strings are themselves the
catalog keys. A missing key in the Chinese catalog silently falls back
to the English source so the UI never goes blank, and so adding a new
string in code does not require a matching catalog entry on the same
commit. ``t(en, **kwargs)`` substitutes named placeholders after
lookup, so format strings translate cleanly.

CJK glyphs occupy two terminal cells; column-aligned labels and table
headers must use :func:`pad_cells` rather than ``str.ljust``, which
counts code points instead of cells.
"""

from __future__ import annotations

import os
from typing import Final

# Lazy cell-width helper: avoids importing `rich` (~22 ms) on fast / `--json`
# CLI invocations, and takes an O(1) fast path for pure-ASCII strings in TUI
# hot loops.
_rich_cell_len = None


def cell_len(text: str) -> int:
    """Terminal cell width of ``text`` (lazy-imports ``rich.cells`` on non-ASCII)."""
    if text.isascii() and text.isprintable():
        return len(text)
    global _rich_cell_len
    if _rich_cell_len is None:
        from rich.cells import cell_len as _cl
        _rich_cell_len = _cl
    return _rich_cell_len(text)


_cell_len = cell_len

# Public language codes — kept short so ``--lang zh`` reads naturally.
EN: Final = "en"
ZH: Final = "zh"
_VALID = (EN, ZH)

_lang: str = EN


def get_lang() -> str:
    """Return the active language code (``"en"`` or ``"zh"``)."""
    return _lang


def set_lang(lang: str) -> None:
    """Force the active language. Callers are typically the CLI on
    startup; tests use this to flip languages without going through
    environment variables."""
    global _lang
    if lang not in _VALID:
        raise ValueError(f"unsupported language: {lang!r}")
    _lang = lang


_macos_apple_lang_cache: str | None = None


def _detect_macos_apple_lang() -> str:
    """Detect macOS Aqua preferred language when POSIX ``LANG``/``LC_*`` are
    absent (for example inside ``launchd`` background jobs)."""
    global _macos_apple_lang_cache
    if _macos_apple_lang_cache is not None:
        return _macos_apple_lang_cache
    import sys

    if sys.platform != "darwin":
        _macos_apple_lang_cache = EN
        return EN
    try:
        from Foundation import NSLocale  # type: ignore[import-not-found]

        langs = NSLocale.preferredLanguages()
        if langs:
            first = str(langs[0] or "").strip().lower()
            _macos_apple_lang_cache = ZH if first.startswith("zh") else EN
            return _macos_apple_lang_cache
    except Exception:
        pass
    _macos_apple_lang_cache = EN
    return EN


def detect_default_lang(env: dict[str, str] | None = None) -> str:
    """Pick a default language from explicit env vars, then locale.

    The TUI calls this once on startup with ``os.environ``. Tests pass
    a synthetic dict to avoid leaking the host's locale into asserts.
    """
    src = os.environ if env is None else env
    explicit = (src.get("DITING_LANG") or "").strip().lower()
    if explicit in _VALID:
        return explicit
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        raw = (src.get(var) or "").strip().lower()
        if not raw:
            continue
        if raw.startswith("zh"):
            return ZH
        if raw.startswith("en"):
            return EN
    if env is None:
        return _detect_macos_apple_lang()
    return EN


def resolve_lang(cli_override: str | None, env: dict[str, str] | None = None) -> str:
    """Resolve the final language given an optional CLI override.

    ``cli_override`` is the exact value passed to ``--lang`` (already
    validated by argparse), or ``None`` if the flag was absent.
    """
    if cli_override:
        if cli_override not in _VALID:
            raise ValueError(f"unsupported language: {cli_override!r}")
        return cli_override
    return detect_default_lang(env)


def t(en: str, **kwargs: object) -> str:
    """Look up the active-language version of ``en`` and substitute kwargs.

    Falls back to ``en`` if the catalog lacks the key. Keyword
    arguments are required when the source uses ``{placeholder}``
    syntax — both languages share the same placeholder names.
    """
    if _lang == ZH:
        translated = _ZH.get(en, en)
    else:
        translated = en
    if kwargs:
        return translated.format(**kwargs)
    return translated


def pad_cells(text: str, target: int) -> str:
    """Pad ``text`` with trailing spaces so it occupies ``target``
    terminal cells. CJK glyphs count as 2 cells each. Strings already
    at or beyond ``target`` are returned unchanged.
    """
    width = _cell_len(text)
    if width >= target:
        return text
    return text + " " * (target - width)


def fit_cells(text: str, target: int, *, ellipsis: bool = False) -> str:
    """Truncate ``text`` to fit within ``target`` terminal cells, then
    pad to exactly ``target``. Equivalent to ``text[:n].ljust(n)`` for
    ASCII, but cell-correct: a Chinese AP name like ``1F-书房`` keeps
    every glyph instead of having ``房`` chopped in half mid-byte. If
    truncation would land on the second cell of a wide glyph, the glyph
    is dropped entirely so the output is never visibly garbled.

    ``ellipsis=True`` marks an overflow visibly: the text truncates one
    cell short and gains a trailing ``…``, so a chopped value reads as
    truncated instead of as a real (shorter) value (``Device
    Information`` → ``Device Informat…``, never ``Device Informati``).
    Fitting text renders identically in both forms.
    """
    if _cell_len(text) <= target:
        return pad_cells(text, target)
    budget = target - 1 if ellipsis and target >= 2 else target
    if text.isascii():
        out = text[:budget]
        if ellipsis and target >= 2:
            out = out.rstrip() + "…"
        return out + " " * (target - len(out))
    out = ""
    used = 0
    for ch in text:
        w = _cell_len(ch)
        if used + w > budget:
            break
        out += ch
        used += w
    if ellipsis and target >= 2:
        out = out.rstrip() + "…"
        used = _cell_len(out)
    return out + " " * (target - used)


# ---------------------------------------------------------------------
# Chinese catalog. Keys are the English source strings exactly as
# written at the call site; values must preserve every ``{placeholder}``
# from the source. New English strings without a Chinese entry fall
# back to the source, so the UI never goes blank if a translation lags
# the code.
#
# Style choices:
# - Acronyms (SSID / BSSID / RSSI / dBm / SNR / WPA2 / OPEN / ENT /
#   PHY / MCS / NSS / Tx / Max) are kept in English: they read more
#   naturally to Chinese network engineers, and translating them
#   creates needless line-length growth.
# - Tabular column headers stay short (≤ 4 cells) so column widths set
#   for the English UI do not need to grow for the Chinese one.
# ---------------------------------------------------------------------

_ZH: dict[str, str] = {
    # ---- panel titles ----
    "Connection": "连接",
    "Diagnostics": "诊断",
    "Nearby BSSIDs": "附近 BSSID",
    "Nearby BLE devices": "附近 BLE 设备",
    "Roam log": "漫游日志",
    "Events": "事件",
    "Events log": "事件日志",

    # ---- footer / app bindings ----
    "Quit": "退出",
    "Pause": "暂停",
    "Rescan": "重扫",
    "Sort": "排序",
    "Re-roam": "重选 AP",
    "Zoom": "放大",
    "View": "视图",  # legacy; kept for command-palette / Ctrl+P
    # ---- Startup splash (v1.8.0) ----
    # Pre-alt-screen status block. The two macOS-product strings
    # (`Location Services`, `Bluetooth`) stay English per the acronym /
    # brand-string rule already in this catalog.
    "diting starting...": "diting 启动中…",
    "helper located": "已找到 helper",
    "checking Location Services": "检查 Location Services",
    "checking Bluetooth": "检查 Bluetooth",
    "Toggle Wi-Fi / BLE / Bonjour view": "切换 Wi-Fi / BLE / Bonjour 视图",
    "Toggle Wi-Fi / BLE / Bonjour / LAN view": "切换 Wi-Fi / BLE / Bonjour / LAN 视图",
    "cycle Nearby view: Wi-Fi BSSIDs → BLE → Bonjour → LAN": "切换附近视图：Wi-Fi BSSID → BLE → Bonjour → LAN",
    "list cursor — move selection up / down (Wi-Fi / BLE / Bonjour / LAN)": "列表光标 —— 上 / 下移动选择（Wi-Fi / BLE / Bonjour / LAN）",
    # Shift-P keybinding help — must keep the EN side and the ZH side as
    # a SINGLE concatenated string; `t()` is called at `tui.py:609`
    # against the joined form, not the two physical-source lines.
    "LAN view, public scene only: open consent modal for a one-shot active probe (NBNS / SSDP / mDNS) — see below": "LAN 视图（仅公共场景）：打开一次性主动探测（NBNS / SSDP / mDNS）的同意弹窗 —— 详见下方",
    # ---- mDNS / Bonjour panel ----
    "Nearby Bonjour devices": "附近 Bonjour 设备",
    "(no Bonjour devices yet — scanning...)": "(暂未发现 Bonjour 设备 —— 搜索中...)",
    "host": "主机",
    "Visible Bonjour  ": "可见 Bonjour  ",
    "Top services  ": "主要服务  ",
    "Top vendors  ": "主要厂商  ",
    "{n} service types": "{n} 种服务",
    # ---- LAN inventory panel ----
    "Nearby LAN hosts": "附近 LAN 主机",
    "(sweeping subnet…)": "(正在扫描子网…)",
    "LAN inventory  ": "LAN 清单  ",
    "Subnet  ": "子网  ",
    "Last sweep  ": "上次扫描  ",
    "{n} hosts": "{n} 台主机",
    "{n} named (Bonjour)": "{n} 台有名字 (Bonjour)",
    "{n} unknown vendor": "{n} 台厂商未知",
    "{n} random MAC": "{n} 台随机 MAC",
    "  · capped": "  · 已截断",
    "(random MAC)": "(随机 MAC)",
    "this Mac": "本机",
    "gateway": "网关",
    "name": "名称",
    "IP": "IP",
    "MAC": "MAC",
    "LAN host": "LAN 主机",
    "Identity": "身份",
    "Network": "网络",
    "Bonjour services": "Bonjour 服务",
    "Activity": "活动",
    "Name": "名称",
    "Vendor": "厂商",
    "Role": "角色",
    "Reverse DNS": "反向 DNS",
    "Latency": "延迟",
    "TTL": "TTL",
    "Reachable": "可达",
    "this sweep": "此次扫描",
    "never": "从未",
    "(no Bonjour services)": "（无 Bonjour 服务）",
    "First seen": "首次出现",
    "Last seen": "上次出现",
    # LAN device-class values. Surfaced in the Class row of the
    # detail modal and, in Phase 4, the new Class column on the LAN
    # row. Translated only at render time via t() so the JSONL
    # event log carries the EN tokens.
    "Class": "分类",
    "phone": "手机",
    "tablet": "平板",
    "laptop": "笔记本",
    "desktop": "台式机",
    "tv": "电视",
    "camera": "摄像头",
    "smart-home": "智能家居",
    "printer": "打印机",
    "nas": "NAS",
    "gaming": "游戏机",
    "speaker": "音箱",
    "router": "路由器",
    # TTL fingerprint class names — surfaced parenthesised in the
    # TTL row, e.g. `TTL 64 (unix)`.
    "unix": "Unix 族",
    "windows": "Windows",
    # LAN UX chips. `[new]` flags rows where first_seen is within
    # the last 24 h; `[probing]` shows in the LAN subtitle while a
    # consented one-shot probe sweep is in flight.
    "[new]": "[新]",
    "[probing]": "[探测中]",
    # LAN detail modal — Active discovery section (Phase 2/4).
    "Model": "型号",
    "Active discovery": "主动探测",
    "NBNS": "NBNS",
    "UPnP server": "UPnP 标识",
    "Friendly name": "友好名称",
    "(not probed)": "（未主动探测）",
    # Bonjour detail modal — LAN cross-reference section (Tier B).
    # "LAN host" + "class" already catalogued above (LAN detail modal).
    "vendor (OUI)": "厂商 (OUI)",
    # Public-scene one-shot consent modal. Each string here gets a
    # ZH translation so DITING_LANG=zh users see the same flow in
    # their language.
    "Active LAN probing": "LAN 主动探测",
    "Scene:": "场景：",
    "Network:": "网络：",
    "(disassociated)": "（未连接 Wi-Fi）",
    "Active probing sends UDP packets to OTHER hosts on this network:": (
        "主动探测会向当前网络中的其他设备发送 UDP 报文："
    ),
    "On a public network you accept that:": "在公共网络下你需要明确：",
    "other guests' devices receive your probes": (
        "其他客人的设备会收到你的探测包"
    ),
    "hotel / airport IDS may flag this as scanning": (
        "酒店 / 机场的 IDS 可能将其判定为扫描行为"
    ),
    "captive portals may rate-limit or disconnect": (
        "网关 captive portal 可能限速甚至踢出网络"
    ),
    "One-shot probe. Re-confirm next time.": (
        "单次探测。下次再按需重新确认。"
    ),
    "esc cancel": "esc 取消",
    "wait 2s": "等待 2 秒",
    "y probe now": "y 立即探测",
    "Esc / i to close": "Esc / i 关闭",
    " ago": " 前",
    "now": "刚刚",
    "—": "—",
    # Bonjour service categories.
    "AirPlay audio": "AirPlay 音频",
    "Chromecast": "Chromecast",
    "Sonos": "Sonos",
    "Printer": "打印机",
    "File share": "文件共享",
    "Mac": "Mac",
    "HomeKit": "HomeKit",
    # Apple Continuity protocol — keep the brand string verbatim. `配对`
    # (pèiduì) reads as Bluetooth pairing in Chinese, a different
    # mental model than what `_companion-link._tcp` actually represents.
    "Apple Companion": "Apple Companion",
    "Screen sharing": "屏幕共享",
    "SSH": "SSH",
    "HTTP": "HTTP",
    "Thread": "Thread",
    "Matter": "Matter",
    "→ {view}": "→ {view}",
    "Help": "帮助",
    "Basics": "基础知识",
    "Close": "关闭",

    # ---- header subtitle ----
    "sort: {mode}": "排序：{mode}",
    "  · sort: {mode}": "  · 排序：{mode}",
    "scan {n}s": "扫描间隔 {n}s",
    "sweep {n}s": "扫描间隔 {n}s",
    "PAUSED": "已暂停",
    "ap": "AP",
    "signal": "信号",
    "service": "服务",
    "by-host": "按 host",
    "view: {mode}": "视图：{mode}",
    "wifi": "Wi-Fi",
    "ble": "BLE",

    # ---- Connection panel ----
    "(not associated)": "(未连接)",
    "(unknown)": "(未知)",
    "  · country {cc}": "  · 区码 {cc}",
    "Channel": "信道",
    "PHY / Sec": "PHY / 加密",
    "Tx / Max": "Tx / Max",
    "{tx}  /  {max}": "{tx}  /  {max}",
    "(idle)": "（空闲）",
    "MCS / NSS": "MCS / NSS",
    "{mcs}  ·  {nss}": "{mcs}  ·  {nss}",
    " streams": " 空间流",
    "Noise": "噪声",
    "IP / Router": "IP / 网关",
    "This Mac": "本机 MAC",
    "Signal": "信号",
    "  * Tx and Max use different CoreWLAN APIs and may diverge.":
        "  * Tx 与 Max 来自 CoreWLAN 不同 API，数值可能不一致。",

    # ---- Scan panel ----
    "(scanning...)": "(扫描中…)",
    "  · scanned {n}s ago": "  · {n}s 前扫描",
    "  · identity TCC-redacted": "  · 标识被 TCC 隐藏",
    "(no APs from last scan — likely throttle, retrying)":
        "(上次扫描无返回 — 可能被限流，重试中)",

    # ---- Scan list column headers ----
    # "RSSI", "SSID", "BSSID" stay English by design (acronyms).
    "channel": "信道",
    "band": "频段",
    "AP host": "AP",
    "security": "加密",
    "width": "带宽",

    # ---- Scan list cell placeholders ----
    "(redacted)": "(已遮蔽)",
    "(hidden)": "(隐藏)",

    # ---- Scan list group summary (by-AP mode) ----
    "BSSID": "BSSID",
    "BSSIDs": "BSSID",   # Chinese has no plural form
    "  ·  {n} SSID": "  ·  {n} 个 SSID",
    "  ·  {n} SSIDs": "  ·  {n} 个 SSID",
    "  ·  {n} {bssid_word}  ·  {rssi_part}":
        "  ·  {n} 个 {bssid_word}  ·  {rssi_part}",
    "  · current": "  · 当前连接",

    # ---- Roam log ----
    "(no roam events yet)": "(暂无漫游事件)",
    "(no events yet)": "(暂无事件)",
    "same AP": "同一 AP",
    "[band switch on {ap}: {prev_band} -> {new_band}]":
        "[同 AP 切频段 {ap}：{prev_band} → {new_band}]",
    "[inter-AP roam]": "[跨 AP 漫游]",

    # ---- App notifications ----
    "Wi-Fi off → on — reconnecting via auto-join (2-5 s)":
        "Wi-Fi 关 → 开，正在通过自动加入重连（2-5 秒）",
    "no Wi-Fi interface": "未发现 Wi-Fi 网卡",

    # ---- Diagnostics: waiting state ----
    "(waiting for scan data...)": "(等待扫描数据…)",

    # ---- BLE panel ----
    "(no BLE devices yet — scanning...)": "(暂无 BLE 设备，扫描中…)",
    "(BLE permission required)": "(需要蓝牙权限)",
    "(BLE helper unavailable — run `make helper` then re-open it)":
        "(辅助进程不可用 —— 跑 `make helper` 后重新 open 它)",
    "(installed helper is too old; rebuild with `make helper`)":
        "(已安装的辅助进程太旧；用 `make helper` 重新构建)",
    "(BLE error — Bluetooth may be off in Control Center)":
        "(BLE 出错 —— 系统蓝牙可能在控制中心被关掉了)",
    "(BLE state unknown — waiting for helper)":
        "(BLE 状态未知 —— 等待辅助进程)",

    # ---- BLE diagnostics panel (parallel to Wi-Fi diagnostics) ----
    "(BLE diagnostics will appear after permission is granted)":
        "(授权后才会显示 BLE 诊断)",
    "(BLE warming up — waiting for helper...)":
        "(BLE 扫描初始化中 —— 等待辅助进程…)",
    "(BLE diagnostics unavailable)":
        "(BLE 诊断当前不可用)",
    "Visible BLE  ": "可见 BLE  ",
    "{n} total": "共 {n} 个",
    "{n} advertising": "{n} 个广播中",
    "  ·  {n} connectable": "  ·  {n} 可连接",
    "  ·  {n} anonymous": "  ·  {n} 匿名",
    "Vendors  ": "厂商  ",
    "Categories  ": "类别  ",
    "Closest  ": "最强  ",
    "(none)": "(无)",
    "(anonymous)": "(匿名)",
    "(rotating ID)": "(临时标识)",
    "Raw name": "原始名称",
    "  ×{n}": "  ×{n}",
    "(+{n} rotations folded)": "(已折叠 {n} 次轮换)",
    "{n} other": "{n} 其他",
    # events-cascade-census-fold: at-launch census summary row
    "session start": "会话开始",
    "{n} devices already present": "已在场 {n} 个设备",
    "enter to expand": "回车展开",
    "enter to collapse": "回车收起",
    # add-insight-events: live insight one-liners (insights.format_insight_summary)
    "{n} unfamiliar devices appeared together": "{n} 个陌生设备同时出现",
    "Wi-Fi dropped {n} times recently": "Wi-Fi 最近断开 {n} 次",
    "Packet loss observed (peak {pct}%)": "观察到丢包（峰值 {pct}%）",
    "Latency spikes without loss — likely jitter": "延迟抖动但无丢包 —— 可能是抖动",
    "AP band-steering: {n} roams, mostly band switches": "AP 频段引导：{n} 次漫游，多为频段切换",
    # add-threat-detections: critical threat one-liners + label
    "Possible evil twin: SSID {ssid} now on a {vendor} AP": "疑似 evil twin：SSID {ssid} 现在跑在 {vendor} 的 AP 上",
    "Possible deauth storm: {n} rapid disconnects": "疑似 deauth 风暴：{n} 次快速断连",
    "A device has stayed with you across {n} locations": "有设备跨 {n} 个地点一直跟着你",
    "Security downgrade on {ssid}: {was} → {now}": "{ssid} 安全性降级：{was} → {now}",
    "Remote camera session started": "远程摄像头会话已开始",
    "Remote camera session stopped ({frames} frames, {reason})": "远程摄像头会话已停止（{frames} 帧，{reason}）",
    # Service-category labels for ble.py.service_category() return values
    # are already translated below in the BLE table area; nothing extra
    # needed here.
    "(merged {n})": "(合并 {n})",
    "  · {n}s ago": "  · {n}s 前",
    "{n}s": "{n}s",
    "vendor": "厂商",
    "class": "分类",
    "services": "服务",
    "last seen": "最近见到",
    "online": "在线",
    "id": "ID",
    # SSID is a Wi-Fi acronym, kept English in both locales.
    "SSID": "SSID",
    "BLE device": "BLE 设备",
    "type": "类型",
    "device class": "设备类别",
    "identifier": "标识符",
    "flags": "标志",
    "connected": "已连接",
    "connectable": "可连接",
    "vendor unknown": "厂商未知",
    "smoothed": "平滑",
    "tx power": "发射功率",
    "distance": "距离",
    "rough free-space estimate": "自由空间粗略估算",
    "samples over": "个样本，窗口",
    "rssi history": "RSSI 历史",
    "first seen": "首次见到",
    "ago": "前",
    # Idiomatic ZH ordering puts the value last; the EN-shape
    # "(~1772 ms 两次广播间隔)" reads as if value and noun were
    # transposed. The key carries the value placeholder explicitly so
    # both sides can re-arrange independently.
    "between ads": "两次广播间隔",
    "~{n} ms between ads": "广告间隔约 {n} ms",
    "ad count": "广播次数",
    "merged": "合并",
    "rotated UUIDs folded": "已折叠轮换 UUID",
    "Services": "服务",
    "(none advertised)": "(未广播)",
    "Extra UUID lists": "额外 UUID 列表",
    "solicited": "请求",
    "overflow": "溢出",
    "Manufacturer data": "厂商数据",
    "(no manufacturer-specific data)": "(无厂商专属数据)",
    "decoded as": "解码为",
    "raw payload": "原始载荷",
    "bytes": "字节",
    "Decoded payload": "解码后内容",
    "Service data": "服务数据",
    "(uncategorised)": "(未分类)",
    # ---- Wi-Fi detail modal (`i` / `enter` on a scan row) ----
    "Wi-Fi access point": "Wi-Fi 接入点",
    "Radio": "射频",
    "Beacon IE": "Beacon IE",
    "AP name": "AP 名称",
    "channel width": "信道带宽",
    "PHY mode": "PHY 模式",
    "noise": "噪声",
    "SNR": "SNR",
    "BSS load": "BSS 负载",
    "BSS station count": "BSS 终端数",
    "802.11r": "802.11r",
    "802.11k": "802.11k",
    "802.11v": "802.11v",
    "yes": "是",
    "no": "否",
    "country code": "区码",
    "(associated)": "(当前连接)",
    "(redacted by TCC — grant Location Services for full data)":
        "(TCC 已遮蔽 —— 授予定位服务后才能看到完整数据)",
    # ---- Bonjour detail modal (`i` / `enter` on a service row) ----
    "Bonjour service": "Bonjour 服务",
    "TXT records": "TXT 记录",
    "instance": "实例",
    "service type": "服务类型",
    "category": "类别",
    "port": "端口",
    "addresses": "地址",
    "<{n}-byte payload>": "<{n} 字节载荷>",
    "hex": "16 进制",
    "(empty)": "(空)",
    # Service categories — translation matches the spec list. Anything
    # not in this catalog (raw 16-bit UUIDs etc.) passes through as-is.
    "Audio": "音频",
    "HID": "HID",
    "HID Keyboard": "键盘",
    "HID Mouse": "鼠标",
    "Heart Rate": "心率",
    "Find My": "查找网络",
    # Common 16-bit GATT services pulled from the SIG list. Anything
    # the user has any chance of recognising gets a Chinese gloss;
    # niche profiles (Glucose, Cycling Speed and Cadence, etc.) pass
    # through with their English SIG name as a service-column hint.
    "Battery": "电池",
    "Device Information": "设备信息",
    "Generic Access": "通用接入",
    "Generic Attribute": "通用属性",
    "Human Interface Device": "HID",
    "Environmental Sensing": "环境感知",
    "Health Thermometer": "体温计",
    "Blood Pressure": "血压",
    "Glucose": "血糖",
    "Cycling Speed and Cadence": "踏频/速度",
    "Running Speed and Cadence": "跑步速度",
    "Weight Scale": "体重计",
    "Pulse Oximeter": "血氧",
    "Body Composition": "体脂",
    "Continuous Glucose Monitoring": "动态血糖",
    "Current Time": "时间同步",
    "User Data": "用户数据",
    "Battery Service": "电池服务",
    "Immediate Alert": "即时告警",
    "Link Loss": "链路丢失",
    "Tx Power": "发射功率",

    # ---- BLE deep-identification (v0.6.0) ----
    # Section headers in the two-section BLE panel layout. Brand-name
    # types stay English (iBeacon, AirTag, Tile, SmartTag, Swift Pair,
    # Eddystone-{UID,URL,TLM,EID}) — they are proper nouns. Apple's
    # Nearby Info device classes (iPhone / iPad / Mac / Apple TV /
    # HomePod / Apple Watch) likewise stay English.
    "Connected": "已连接",
    "Advertising": "正在广播",
    "Connected  ": "已连接  ",
    "{n} peripherals": "{n} 个外设",
    "Find My target": "Find My 目标",
    # Apple Continuity protocol type-byte labels. iBeacon / AirTag stay
    # as proper nouns; the others get a brief Chinese gloss describing
    # the broadcast intent so a user can tell at a glance whether the
    # nearby Apple device is offering AirDrop, ringing AirPods, etc.
    "AirDrop": "AirDrop",
    "AirPods": "AirPods",
    "AirPlay target": "AirPlay 接收",
    "AirPlay source": "AirPlay 源",
    "Watch pairing": "Watch 配对",
    "Handoff": "接力",
    "Tethering target": "热点共享端",
    "Tethering source": "热点客户端",
    "Nearby Action": "附近请求",
    # Half-translated `Apple 邻近` reads as an incomplete adjective phrase;
    # keep the brand string verbatim like Apple Companion / AirPlay.
    "Apple Proximity": "Apple Proximity",
    "Apple Continuity": "Apple Continuity",
    "MS device beacon": "Microsoft 信标",
    "{n} samples": "{n} 次采样",

    # ---- CLI --help ----
    # NOTE: CLI --help / usage text is English-only by design (agent /
    # dev-facing; the prior bilingual block had drifted). See cli._usage.
    "diting: unknown subcommand {cmd!r}":
        "diting：未知子命令 {cmd!r}",
    "note: writing JSONL events to {path}":
        "提示：JSONL 事件正写入 {path}",
    "tip: summarise this session with\n"
    "       diting analyze {path}":
        "提示：本次会话可用以下命令生成报告：\n"
        "       diting analyze {path}",

    # ---- `diting once` plain-text output ----
    "backend:    {name}": "后端：    {name}",
    "status:     not associated": "状态：    未连接",
    "timestamp:  {ts}": "时间：    {ts}",
    "Country": "区码",
    "Router": "网关",
    "note: SSID/BSSID via SCDynamicStore fallback (CoreWLAN is redacted).\n":
        "提示：SSID 与 BSSID 来自 SCDynamicStore 旁路（CoreWLAN 已被隐藏）。\n",

    # ---- `diting watch` plain-text banner ----
    "backend: {name}  (Ctrl+C to quit)": "后端：{name}  (Ctrl+C 退出)",
    "inventory: {n_aps} APs, {n_overrides} overrides — {path}":
        "清单：{n_aps} 台 AP，{n_overrides} 条覆盖 — {path}",

    # ---- TUI launch flow: helper auto-build / grant prompts ----
    "note: diting-tianer not found and could not be built.\n"
    "      Scan list will be TCC-redacted. To fix, install the\n"
    "      Swift toolchain (Xcode CLT) and rerun, or build helper/\n"
    "      manually. See README's helper section.":
        "提示：未找到 diting-tianer，且自动构建失败。\n"
        "      扫描列表将被 TCC 隐藏。请安装 Swift 工具链（Xcode CLT）\n"
        "      后重试，或手动构建 helper/ 目录。详见 README 的\n"
        "      「Helper」一节。",
    "note: helper found but not in an .app bundle; cannot trigger\n"
    "      Location Services prompt. Scan list will be redacted.":
        "提示：找到 helper，但它不在 .app 包内，无法触发「定位服务」\n"
        "      授权弹窗。扫描列表将被隐藏。",
    "Launching helper {bundle}": "启动辅助进程 {bundle}",
    "to grant Location Services. Click Allow when macOS asks.":
        "请在 macOS 弹窗中点 Allow 授予「定位服务」权限。",
    "(Ctrl+C to skip and start the TUI with redacted scan rows.)":
        "(按 Ctrl+C 可跳过，TUI 会以隐藏的扫描行启动。)",
    "  failed to open helper: {err}": "  启动 helper 失败：{err}",
    "Permission granted — starting TUI.": "授权成功，正在启动 TUI。",
    "(no grant after {n}s; starting TUI anyway.\n"
    " rerun diting after granting to see unredacted scan.)":
        "({n} 秒内未授权，TUI 仍将启动。\n"
        " 授权后重新运行 diting 即可看到未隐藏的扫描数据。)",
    "Skipped; starting TUI with redacted scan.":
        "已跳过，TUI 将以隐藏的扫描数据启动。",

    # ---- Bootstrap two-permission flow (Location + Bluetooth) ----
    "note: helper found but not in an .app bundle; cannot trigger\n"
    "      macOS permission prompts. Scan list will be redacted\n"
    "      and BLE view will be empty.":
        "提示：找到了 helper 但它不在 .app 包内，无法触发 macOS 授权弹窗。\n"
        "      扫描列表会被遮蔽，BLE 视图会是空的。",
    "Permissions required:": "需要以下权限：",
    "Permissions needed": "需要授权",
    "  A helper window is opening — click Allow on each prompt "
    "(granted once, kept):":
        "  正在打开一个辅助窗口 —— 在每个弹框点「允许」（授权一次即长期保留）：",
    "  Ctrl+C skips — the affected views stay limited until granted.":
        "  按 Ctrl+C 可跳过 —— 相关视图在授权前会保持受限。",
    "Location: {m}": "定位：{m}",
    "Bluetooth: {m}": "蓝牙：{m}",
    "  ✓ All set — starting diting.": "  ✓ 已就绪 —— 正在启动 diting。",
    "  Not all permissions were granted after {n}s — starting with\n"
    "  limited views. Grant them and rerun diting to unlock the rest.":
        "  {n} 秒内未全部授权 —— 将以受限视图启动。授权后重新运行\n"
        "  diting 即可解锁其余视图。",
    "  Skipped — starting with the permissions already in place.":
        "  已跳过 —— 以当前已有的权限启动。",
    "Location Services (Wi-Fi scan list)": "定位服务（Wi-Fi 扫描列表）",
    "Bluetooth (BLE devices view)": "蓝牙（BLE 设备视图）",
    "Click Allow on each macOS prompt that appears.":
        "在每个弹出的 macOS 授权窗口中点 Allow。",
    "(Ctrl+C to skip and start the TUI with degraded views.)":
        "(按 Ctrl+C 可跳过，TUI 会以受限视图启动。)",
    "  Location: {loc}    Bluetooth: {bt}":
        "  定位：{loc}    蓝牙：{bt}",
    "  Location: {loc}    Bluetooth: {bt}    Notifications: {nt}":
        "  定位：{loc}    蓝牙：{bt}    通知：{nt}",
    "granted": "已授权",
    "waiting": "等待中",
    "All permissions granted — starting TUI.":
        "所有权限已授予 —— 正在启动 TUI。",
    "(no full grant after {n}s; starting TUI anyway with whatever\n"
    " permissions did land. Rerun diting after granting to\n"
    " unlock the remaining views.)":
        "({n} 秒内未全部授权，TUI 仍将以当前已有的权限启动。\n"
        " 授权完整之后重新运行 diting 即可解锁剩余视图。)",
    "Skipped; starting TUI with whatever permissions are in place.":
        "已跳过，TUI 将以当前已有的权限启动。",

    # ---- Stale-helper detection (0.4.0 → 0.5.0 upgrade path) ----
    "note: installed helper at {bundle} predates 0.5.0 (no\n"
    "      ble-scan subcommand). The BLE view would wedge\n"
    "      forever. Rebuilding the in-repo helper to use\n"
    "      instead — replace the installed copy at your\n"
    "      convenience.":
        "提示：{bundle} 处的辅助进程比 0.5.0 旧（没有 ble-scan\n"
        "      子命令）。BLE 视图会卡死。临时构建仓库内的辅助\n"
        "      进程顶上 —— 等你方便的时候替换掉那个旧的。",
    "Using freshly-built helper at {path}.":
        "改用新构建的辅助进程：{path}。",
    "warning: could not build a 0.5.0-capable helper. The\n"
    "         BLE view will show an 'incompatible helper'\n"
    "         placeholder; remove the old bundle from\n"
    "         /Applications and run `make helper` to fix.":
        "警告：未能构建 0.5.0 兼容的辅助进程。BLE 视图会显示\n"
        "      「辅助进程不兼容」占位；删掉 /Applications 下\n"
        "      的旧 bundle 后跑 `make helper` 修复。",

    # ---- Diagnostics: visible networks line ----
    "Visible BSSIDs  ": "可见 BSSID  ",
    "{n} total  2.4 GHz: {n2}  5 GHz: {n5}  6 GHz: {n6}":
        "共 {n} 个  2.4 GHz: {n2}  5 GHz: {n5}  6 GHz: {n6}",
    "  hidden in this scan: {n}": "  本次扫描隐藏：{n}",
    "  redacted: {n}": "  被遮蔽：{n}",
    "  country codes: {codes}": "  区码：{codes}",

    # ---- Diagnostics: warnings line ----
    "Things to notice  ": "提醒  ",
    "{n} open/no-password {b}": "{n} 个 BSSID 无密码",
    "{n} wide 2.4 GHz {b}": "{n} 个 2.4 GHz 宽信道 BSSID",
    "{n} other {b} on your channel": "本机信道上还有 {n} 个 BSSID",
    "mixed country codes nearby": "附近区码混合",
    "No obvious environment warnings from the scan.":
        "扫描未发现明显环境异常。",

    # ---- Diagnostics: recommendations line ----
    "Least crowded channels  ": "最空闲信道  ",
    "Estimated from the scan.": "按扫描结果估算",
    "  {band}: ch{n}": "  {band}: 信道 {n}",
    " (no AP heard)": "（信道无 AP）",

    # ---- Diagnostics: health line ----
    "Current link  ": "当前连接  ",
    "weak signal {dbm} dBm": "信号弱 {dbm} dBm",
    "fair signal {dbm} dBm": "信号一般 {dbm} dBm",
    "usable signal {dbm} dBm": "信号可用 {dbm} dBm",
    "SNR {db} dB": "SNR {db} dB",
    "stronger same-name AP nearby: +{delta} dB ({label})":
        "附近有同名 AP 信号更强：+{delta} dB ({label})",
    "Looks OK": "正常",
    "  press c to re-roam": "  按 c 重选 AP",

    # ---- Diagnostics: roam score line ----
    "Roam score  ": "漫游评分  ",
    "current {n}/100": "当前 {n}/100",
    "  ·  no clearly better same-SSID BSSID": "  ·  暂无明显更优的同名 BSSID",
    "  ·  better candidate {n}/100": "  ·  更优候选 {n}/100",

    # ---- Link-score reasons ----
    "no signal reading": "无信号读数",
    "strong signal": "信号强",
    "good signal": "信号好",
    "usable signal": "信号可用",
    "weak signal": "信号弱",
    "low SNR": "信噪比低",
    "cleaner 6 GHz band": "6 GHz 频段更清净",
    "5 GHz": "5 GHz",
    "2.4 GHz crowding risk": "2.4 GHz 拥挤风险",
    "busy channel": "信道拥挤",
    "some channel sharing": "信道有共享",
    "different security": "加密类型不同",
    "open network": "开放网络",

    # ---- Help modal ----
    "  ·  macOS terminal listening post for Wi-Fi, BLE, link\n"
    "     health, and the RF environment.\n":
        "  ·  macOS 终端的信号监听台 —— Wi-Fi、BLE、链路健康、RF 环境。\n",
    "What": "概览",
    "What you get": "能看到什么",
    "  Live view of which AP / BSSID you're on, the BSSIDs around\n"
    "  you, connection latency / loss / jitter to the gateway and\n"
    "  WAN, an RSSI-variance environment monitor, and a deep BLE\n"
    "  device list — everything macOS hides from its own Wi-Fi\n"
    "  menu plus the diagnostic surfaces it never exposed.\n":
        "  实时看清你连在哪个 AP / BSSID、附近还有哪些 BSSID、到网关 /\n"
        "  WAN 的延迟 / 丢包 / 抖动、基于 RSSI 波动的环境监测，以及完整\n"
        "  的 BLE 设备列表 —— 把 macOS 隐藏掉的 Wi-Fi 信息和它从来没\n"
        "  暴露过的诊断维度都摆出来。\n",
    "Panels": "面板",
    "Conn.": "连接",
    "Scan": "扫描",
    "Diag.": "诊断",
    "Nearby": "附近",
    "Link (gateway / WAN latency, loss, jitter) and":
        "链路（网关 / WAN 延迟、丢包、抖动）与",
    "Environment (RSSI σ across nearby APs)\n":
        "环境（附近各 AP 的 RSSI σ）\n",
    "BSSIDs near you, BLE devices, or Bonjour services (cycle: n)":
        "附近的 BSSID、BLE 设备或 Bonjour 服务（按 n 循环）",
    "BSSIDs near you, BLE devices, Bonjour services, or LAN hosts (cycle: n)":
        "附近的 BSSID、BLE 设备、Bonjour 服务或 LAN 主机（按 n 循环）",
    "strip at the bottom; full browser via m":
        "底部窗格；按 m 打开完整查看器",
    "current AP, signal bar, link / IP / radio details":
        "当前 AP、信号条、链路 / IP / 无线参数",
    "every BSSID in range, grouped by physical AP":
        "范围内所有 BSSID，按物理 AP 分组",
    "band-switch and inter-AP roam events as they happen":
        "频段切换与跨 AP 漫游事件实时记录",
    "Bindings": "按键",
    "quit": "退出",
    "pause / resume polling": "暂停 / 恢复刷新",
    "force a rescan now (CoreWLAN ~5 s throttle still applies)":
        "立即重新扫描（CoreWLAN 仍有 ~5 s 限流）",
    "cycle scan sort:  by AP  ↔  by signal":
        "扫描排序切换：按 AP ↔ 按信号",
    "cycle sort: Wi-Fi (AP/signal), BLE (RSSI/seen/vendor/name), Bonjour (service/host)":
        "排序切换：Wi-Fi（按 AP/信号）、BLE（信号/时间/厂商/名称）、Bonjour（按服务/主机）",
    "Wi-Fi view only: force re-roam (cycle Wi-Fi off/on so the":
        "仅 Wi-Fi 视图：重选 AP（关再开 Wi-Fi，让系统",
    "OS re-picks the strongest BSSID — fixes sticky associations)\n":
        "重新挑选最强 BSSID —— 解决卡死在弱 AP 的问题）\n",
    "zoom — maximize the Nearby list panel (z or Esc restores)":
        "放大 —— 将附近列表面板放大到全屏（z 或 Esc 还原）",
    "toggle this help": "切换帮助",
    "cycle Nearby view: Wi-Fi BSSIDs → BLE → Bonjour":
        "切换附近视图：Wi-Fi BSSID → BLE → Bonjour",
    "open Wi-Fi basics for SSID, BSSID, channel, band, security":
        "打开 Wi-Fi 基础知识：SSID / BSSID / 信道 / 频段 / 加密",
    "open Wi-Fi / BLE basics glossary":
        "打开 Wi-Fi / BLE 术语表",
    "open the companion pairing screen (forward events to a phone)":
        "打开手机配对界面（把事件转发到手机）",
    "list cursor — move selection up / down (Wi-Fi / BLE / Bonjour)":
        "列表光标——上下移动选中行（Wi-Fi / BLE / Bonjour 三个视图）",
    "inspect the selected row (open detail modal)":
        "查看选中的行（打开详情）",
    "open the Events browser (filterable list, per-AP σ":
        "打开事件查看器（可过滤列表、各 AP σ",
    "baseline, last-hour σ sparkline)\n":
        "基线、最近一小时 σ 走势）\n",
    "AP aliases (optional)": "AP 别名（可选）",
    "  Drop ./aps.yaml (next to aps.example.yaml in the cloned repo)\n"
    "  listing your APs by management MAC; diting renders friendly\n"
    "  names ('1F-bedroom') in place of MAC fragments ('?af:5e:a7').\n"
    "  Without the file the tool still works — every BSSID gets an\n"
    "  auto-cluster label like '?AB:CD:EF' so radios of the same\n"
    "  physical AP still group together.\n":
        "  在 ./aps.yaml（与 aps.example.yaml 同目录，通常是 clone\n"
        "  出来的仓库根目录）里按管理 MAC 列出你的 AP，diting 会把\n"
        "  MAC 片段（'?af:5e:a7'）显示成可读名字（'1F-书房'）。没有\n"
        "  这份文件也能用 —— 每个 BSSID 会自动获得形如 '?AB:CD:EF' 的\n"
        "  聚簇标签，同一台物理 AP 的所有无线电仍然会被分到同一组。\n",
    "Helper": "辅助进程",
    "Helper bundle": "辅助进程包",
    "Events modal (m)": "事件查看器（m）",
    "Insights & threats": "洞察与威胁",
    "BLE view": "BLE 视图",
    "Subcommands": "子命令",
    "(no subcommand)": "（无子命令）",
    "launch the TUI dashboard (this view)":
        "启动 TUI 仪表盘（即当前视图）",
    "print current connection details and exit":
        "打印当前连接信息并退出",
    "stream events as plain text until Ctrl+C":
        "纯文本输出事件流，Ctrl+C 退出",
    "headless JSONL events for long-runs / Home Assistant":
        "无界面 JSONL 事件流，适合长时运行 / Home Assistant",
    "record an empty-room σ baseline (default 300 s)":
        "采集空房间的 σ 基线（默认 300 秒）",
    "read a JSONL log and print rule-based insights":
        "读取 JSONL 日志，输出基于规则的洞察",
    "monitor (headless event stream)": "monitor（无界面事件流）",
    "Event log (--log) — TUI + monitor share the schema":
        "事件日志（--log） —— TUI 和 monitor 共用同一份 schema",
    "\n"
    "  Adds a background JSONL writer to the normal TUI session.\n"
    "  Same event schema as `diting monitor`, append-mode, line-\n"
    "  buffered + flushed after every event — already-emitted events\n"
    "  survive Ctrl+C, kill, or even an unhandled traceback. Only a\n"
    "  kernel panic / power loss between an event and the next disk\n"
    "  sync window can drop something.\n"
    "\n"
    "  The schema is locale-stable (English keys / values regardless\n"
    "  of DITING_LANG) so log analysis scripts and AI consumers\n"
    "  do not break when you toggle the UI to Chinese. User-supplied\n"
    "  strings — SSID, AP names from aps.yaml — pass through as UTF-8\n"
    "  so a Chinese SSID like 咖啡馆 stays grep-able in the file.\n":
        "\n"
        "  在正常 TUI 会话之上增加一个后台 JSONL 写入器。事件 schema 与\n"
        "  `diting monitor` 一致，append 模式 + 每个事件落盘 ——\n"
        "  Ctrl+C / kill / 异常 traceback 都不会丢已经写入的事件。\n"
        "  只有内核 panic / 断电这种掉电场景才可能丢失刚写还没落盘的数据。\n"
        "\n"
        "  schema 与界面语言无关（无论 DITING_LANG 设置什么，写入文件\n"
        "  的 keys / values 都保持英文），日志分析脚本和 AI 消费方不会\n"
        "  因为 UI 切到中文而失效。用户自定义字符串 —— SSID、aps.yaml 里\n"
        "  的 AP 名字 —— 以 UTF-8 原样写入，中文 SSID 像 咖啡馆 这样的\n"
        "  在文件里仍可直接 grep。\n",
    "\n"
    "  Long-running JSONL stream — one event per line. No TUI, no\n"
    "  cursor movement, safe to redirect / pipe / tail. Events:\n"
    "    link_state    — associate / disassociate (BSSID, SSID)\n"
    "    roam          — band switch or inter-AP roam\n"
    "    rf_stir       — RSSI variance spike with confidence tag\n"
    "    latency_spike — gateway or WAN RTT above threshold\n"
    "    loss_burst    — gateway or WAN probe loss above threshold\n"
    "\n"
    "  Flags:\n"
    "    --out FILE    append JSONL to FILE (line-buffered) instead\n"
    "                  of stdout. Survives session disconnects.\n"
    "    --notify      raise a macOS Notification Centre alert when an\n"
    "                  anomaly fires (rf_stir / latency_spike /\n"
    "                  loss_burst) — and, in the TUI, when a note / warn /\n"
    "                  critical insight or threat fires. Per-(type, target)\n"
    "                  silence window (default 60 s; DITING_NOTIFY_SILENCE_S).\n"
    "                  rf_stir gated by DITING_NOTIFY_STIR_CONFIDENCE\n"
    "                  (high|medium|all, default high). Also valid on\n"
    "                  the default TUI subcommand: `diting --notify`.\n"
    "    --gateway IP  override gateway probe target. Default: the\n"
    "                  router IP from the active connection.\n"
    "    --wan IP      override WAN probe target. Default: the\n"
    "                  first non-gateway DNS server detected via\n"
    "                  SCDynamicStore. Probe is TCP/53 connect.\n"
    "\n"
    "  Examples:\n"
    "    diting monitor                              # to stdout\n"
    "    diting monitor --out ~/wifi.jsonl --notify  # daemon-ish\n"
    "    diting monitor --gateway 192.168.1.1 --wan 1.1.1.1\n"
    "\n"
    "  Tail-friendly: each line is a self-contained JSON object\n"
    "  with a top-level 'ts' (ISO-8601) and 'type'. Pipe through\n"
    "  jq for filtering: `tail -F wifi.jsonl | jq 'select(.type==\"roam\")'`\n":
        "\n"
        "  长时运行的 JSONL 事件流 —— 每行一个事件。无 TUI、无光标移动，\n"
        "  可安全重定向 / 管道 / tail。事件类型：\n"
        "    link_state    — 关联 / 断开（BSSID、SSID）\n"
        "    roam          — 频段切换或跨 AP 漫游\n"
        "    rf_stir       — RSSI 波动尖峰，带置信度标签\n"
        "    latency_spike — 网关或 WAN 的 RTT 超阈值\n"
        "    loss_burst    — 网关或 WAN 探测丢包超阈值\n"
        "\n"
        "  参数：\n"
        "    --out FILE    将 JSONL 追加到 FILE（行缓冲），而非输出到\n"
        "                  stdout。会话断开后仍持续写入。\n"
        "    --notify      异常事件触发 macOS 通知中心横幅（覆盖 rf_stir /\n"
        "                  latency_spike / loss_burst）—— 在 TUI 里，note /\n"
        "                  warn / critical 级的洞察或威胁触发时也会通知。按\n"
        "                  (type, target) 维度做静默窗口（默认 60 s，\n"
        "                  DITING_NOTIFY_SILENCE_S 可覆盖）；rf_stir 按\n"
        "                  DITING_NOTIFY_STIR_CONFIDENCE 阈值过滤\n"
        "                  （high|medium|all，默认 high）。默认 TUI 子\n"
        "                  命令同样支持：`diting --notify`。\n"
        "    --gateway IP  覆盖网关探测目标。默认为当前连接的路由器 IP。\n"
        "    --wan IP      覆盖 WAN 探测目标。默认为通过 SCDynamicStore\n"
        "                  检测到的第一个非网关 DNS。探测使用 TCP/53\n"
        "                  连接握手。\n"
        "\n"
        "  示例：\n"
        "    diting monitor                              # 输出到 stdout\n"
        "    diting monitor --out ~/wifi.jsonl --notify  # 类守护进程\n"
        "    diting monitor --gateway 192.168.1.1 --wan 1.1.1.1\n"
        "\n"
        "  适合 tail：每行是一个独立的 JSON 对象，顶层包含 ts（ISO-8601）\n"
        "  和 type 字段。可用 jq 过滤：\n"
        "  `tail -F wifi.jsonl | jq 'select(.type==\"roam\")'`\n",
    "  Filterable scroll of every event the dashboard has detected:\n"
    "  ROAM (AP switches), STIR (RF disturbance from σ baseline),\n"
    "  LATENCY / LOSS (link probe spikes), LINK / NET (associate /\n"
    "  disassociate / network change), BLE / BJ / LAN transitions,\n"
    "  plus the synthesized INSIGHT / THREAT rows (see below).\n"
    "  Use 1–8 / 0 to filter by category. Below the list: a\n"
    "  per-AP σ table summarising which APs are stable vs stirring,\n"
    "  plus a σ sparkline covering the trailing hour.\n":
        "  仪表盘检测到的所有事件可过滤滚动列表：\n"
        "  ROAM（AP 切换）、STIR（基于 σ 基线的 RF 扰动）、\n"
        "  LATENCY / LOSS（链路探测尖峰）、LINK / NET（关联 / 断开 /\n"
        "  网络切换）、BLE / BJ / LAN 的出现与消失，以及合成的\n"
        "  INSIGHT / THREAT 行（见下）。按 1–8 / 0 切换分类过滤。\n"
        "  列表下方：各 AP σ 表（标出稳定 / 抖动）与最近一小时 σ 走势图。\n",
    "  On top of the raw events above, diting watches the stream and\n"
    "  synthesizes what actually mattered, ranked so the ambient norm\n"
    "  stays quiet:\n"
    "    [INSIGHT]  operational findings — an unfamiliar device cluster\n"
    "               appearing nearby, repeated disconnects, packet loss,\n"
    "               latency without loss (jitter), AP band-steering.\n"
    "    [THREAT]   defensive-security findings (red) — evil-twin (same\n"
    "               SSID, different-vendor AP), deauth-storm (rapid\n"
    "               disconnects), follows-you (an unfamiliar device that\n"
    "               stayed with you across locations), security-downgrade\n"
    "               (a familiar SSID re-joined on a weaker cipher).\n"
    "  Each device/AP carries a familiarity class (first_time / occasional\n"
    "  / habitual / returning) so your everyday environment is suppressed\n"
    "  and only genuine change surfaces. With --notify, note / warn /\n"
    "  threat-level findings also raise a macOS notification (and forward\n"
    "  to a paired phone). Identity is keyed on authoritative signal\n"
    "  (payload / OUI / MAC), never a spoofable name.\n":
        "  在上面的原始事件之上，diting 还会盯着事件流，把真正重要的内容\n"
        "  合成出来，并按重要性排序，让日常的环境噪声保持安静：\n"
        "    [INSIGHT]  运行层面的发现 —— 附近出现一簇陌生设备、反复断连、\n"
        "               丢包、有延迟但无丢包（抖动）、AP 频段引导。\n"
        "    [THREAT]   防御性安全发现（红色）—— evil-twin（同 SSID、不同\n"
        "               厂商的 AP）、deauth-storm（短时间内大量断连）、\n"
        "               follows-you（一台陌生设备跨地点一直跟着你）、\n"
        "               security-downgrade（熟悉的 SSID 以更弱的加密重新接入）。\n"
        "  每台设备 / AP 都带一个熟悉度分类（first_time / occasional /\n"
        "  habitual / returning），从而压制你的日常环境，只让真正的变化\n"
        "  浮现。开启 --notify 后，note / warn / 威胁级别的发现还会弹出\n"
        "  macOS 通知（并转发到已配对的手机）。身份识别只依据权威信号\n"
        "  （payload / OUI / MAC），绝不使用可伪造的名称。\n",
    "  Toggle with n. Two sections: Connected (system-paired\n"
    "  peripherals you're actively using — keyboards, AirPods, Magic\n"
    "  Trackpad) and Advertising (everything broadcasting nearby).\n"
    "  Vendor / device-class identification uses public Bluetooth SIG\n"
    "  data (manufacturer-IDs, GATT services, member UUIDs) plus\n"
    "  Apple Continuity protocol parsing for AirDrop / AirPods /\n"
    "  Watch pairing / Hotspot etc. RSSI is EMA-smoothed for the\n"
    "  sort key so the row order stops jiggling on packet jitter.\n":
        "  按 n 切换。分两组：已连接（系统配对、正在使用的外设 ——\n"
        "  键盘、AirPods、Magic Trackpad），正在广播（附近所有发广播\n"
        "  的设备）。厂商 / 设备类识别基于公开的 Bluetooth SIG 数据\n"
        "  （manufacturer-ID、GATT 服务、member UUID），以及苹果\n"
        "  Continuity 协议解析（AirDrop / AirPods / Watch 配对 / 热点 等）。\n"
        "  RSSI 用 EMA 平滑后作为排序键，列表行序不再因单包抖动而跳动。\n",
    "  macOS 14.4+ redacts the SSID and BSSID of every AP in the scan\n"
    "  list to None unless the calling process has Location Services\n"
    "  permission, and a Python CLI launched from Terminal cannot get\n"
    "  on that list. The helper is a tiny Swift `.app` bundle that\n"
    "  can — diting auto-builds and `open`s it once on first launch,\n"
    "  the user clicks Allow in the macOS prompt, and from then on\n"
    "  diting shells out to the bundle's binary for unredacted scan\n"
    "  data. The TCC grant is persistent; the helper window auto-\n"
    "  closes on grant. Without it the Nearby APs panel works but\n"
    "  every row shows '(redacted)' for SSID and BSSID.\n":
        "  macOS 14.4+ 会把扫描列表里所有 AP 的 SSID 和 BSSID 隐藏成\n"
        "  None，除非调用进程拿到了「定位服务」权限；从终端启动的\n"
        "  Python CLI 进不了授权列表。辅助进程是一个极小的 Swift .app\n"
        "  打包，它可以进列表 —— 首次启动时 diting 会自动编译并\n"
        "  `open` 它一次，你在 macOS 弹窗里点 Allow，后续每次扫描\n"
        "  diting 都会调它的二进制拿到未隐藏的数据。授权是持久的，\n"
        "  辅助进程窗口在授权后会自动关闭。没有它，附近 BSSID 面板\n"
        "  仍可工作，但每行 SSID 和 BSSID 会显示为「(已遮蔽)」。\n",
    "Tunables": "可调参数",
    "  DITING_SCAN_INTERVAL=N    seconds between scans, default 7.\n"
    "                                CoreWLAN throttles around 5 s,\n"
    "                                so values below ~6 yield empty\n"
    "                                scans every other call. Min 3.\n"
    "  DITING_INVENTORY=path     override aps.yaml location.\n"
    "  DITING_HELPER=path        override helper.app path.\n"
    "  DITING_LANG=en|zh         override interface language.\n":
        "  DITING_SCAN_INTERVAL=N    扫描间隔（秒），默认 7。\n"
        "                                CoreWLAN 大约 5 秒限流一次，\n"
        "                                低于 ~6 秒时每隔一次返回空。\n"
        "                                最小 3 秒。\n"
        "  DITING_INVENTORY=path     覆盖 aps.yaml 路径。\n"
        "  DITING_HELPER=path        覆盖 helper.app 路径。\n"
        "  DITING_LANG=en|zh         覆盖界面语言。\n",
    "  DITING_SCAN_INTERVAL=N        seconds between Wi-Fi scans,\n"
    "                                default 7. CoreWLAN throttles\n"
    "                                around 5 s; values below ~6\n"
    "                                yield empty scans. Min 3.\n"
    "  DITING_INVENTORY=path         override aps.yaml location.\n"
    "  DITING_HELPER=path            override helper.app path.\n"
    "  DITING_LANG=en|zh             override interface language.\n"
    "  DITING_LATENCY_WAN_TARGET=ip  override WAN probe target\n"
    "                                (default: auto-detected DNS).\n":
        "  DITING_SCAN_INTERVAL=N        Wi-Fi 扫描间隔（秒），默认 7。\n"
        "                                CoreWLAN 大约 5 秒限流一次，\n"
        "                                低于 ~6 秒时每隔一次返回空。\n"
        "                                最小 3 秒。\n"
        "  DITING_INVENTORY=path         覆盖 aps.yaml 路径。\n"
        "  DITING_HELPER=path            覆盖 helper.app 路径。\n"
        "  DITING_LANG=en|zh             覆盖界面语言。\n"
        "  DITING_LATENCY_WAN_TARGET=ip  覆盖 WAN 探测目标\n"
        "                                （默认：自动检测的 DNS）。\n",
    "made by ": "作者：",
    "Esc or ? to close": "Esc 或 ? 关闭",

    # ---- Basics modal ----
    "Wi-Fi Basics": "Wi-Fi 基础知识",
    "Glossary": "术语表",
    "  ·  the words diting uses in the dashboard\n":
        "  ·  仪表盘里这些术语都是什么意思\n",
    "  ·  every term diting shows in the dashboard\n":
        "  ·  仪表盘里出现的每个术语\n",
    "Wi-Fi": "Wi-Fi",
    "Link health": "链路健康",
    "RF environment": "RF 环境",
    "BLE": "BLE",
    "RSSI / Signal": "RSSI / 信号",
    "Noise / SNR": "Noise / 信噪比",
    "Band": "频段",
    "Width": "带宽",
    "Security": "加密",
    "Roam": "漫游",
    "Roam score": "漫游评分",
    "The Wi-Fi name people choose from, such as Meituan or Guest. "
    "Many access points can broadcast the same SSID.":
        "Wi-Fi 列表里看到的网络名字，比如 Meituan 或 Guest。"
        "多个接入点可以广播同一个 SSID。",
    "The radio identity behind one SSID on one AP/radio. A single "
    "physical AP may expose many BSSIDs when it broadcasts several "
    "SSIDs on 2.4 GHz and 5 GHz.":
        "一个 AP 上某个 SSID 对应的无线电身份。一台物理 AP 在 "
        "2.4 GHz 和 5 GHz 同时广播多个 SSID 时，会暴露多个 BSSID。",
    "diting's best guess for the physical access point that owns "
    "a BSSID. Names you set in ./aps.yaml (optional, next to "
    "aps.example.yaml in the repo) are most accurate; ? labels are "
    "auto-inferred from MAC address patterns when no aps.yaml entry "
    "matches.":
        "diting 推断的「这个 BSSID 属于哪台物理 AP」。"
        "你在 ./aps.yaml（可选，与仓库里的 aps.example.yaml 同目录）"
        "里配置的名字最准确；找不到匹配条目时，会用以 ? 开头的标签"
        "按 MAC 前缀自动推断。",
    "Received signal strength. Less negative is stronger: -45 dBm is "
    "excellent, -65 dBm is usable, and around -75 dBm is weak.":
        "接收信号强度。负值越接近 0 越强：-45 dBm 极好，-65 dBm 可用，"
        "-75 dBm 左右就偏弱了。",
    "Noise is background radio energy. SNR is signal minus noise; "
    "higher is better. Low SNR can cause retries even when the AP is visible.":
        "噪声是背景无线电能量。SNR（信噪比）= 信号 - 噪声，越高越好。"
        "SNR 偏低时即便看得见 AP 也会频繁重传。",
    "The radio range: 2.4 GHz reaches farther but is crowded; 5 GHz is "
    "faster with shorter range; 6 GHz is newer, cleaner, and shorter range.":
        "频段：2.4 GHz 覆盖远但拥挤；5 GHz 更快但距离短；"
        "6 GHz 较新、较干净，距离也短。",
    "The slice of a band the AP is using. APs on the same or nearby "
    "channels share airtime, so a quieter channel can help.":
        "AP 占用的某段频谱。处在相同或相邻信道上的 AP 会争抢空中时间，"
        "选更空的信道能改善体验。",
    "How much spectrum the AP uses, such as 20/40/80 MHz. Wider can be "
    "faster but also easier to interfere with, especially on 2.4 GHz.":
        "AP 占用的频谱宽度，比如 20/40/80 MHz。带宽越大速度可能更快，"
        "也更容易互相干扰，2.4 GHz 上尤其明显。",
    "OPEN means no Wi-Fi-layer password/encryption. ENT means enterprise "
    "authentication. WPA2/WPA3 are password or modern secured modes.":
        "OPEN 表示 Wi-Fi 层没有密码 / 加密。ENT 表示企业认证。"
        "WPA2 / WPA3 是密码或更现代的加密模式。",
    "When the Mac moves from one BSSID to another. Same SSID does not "
    "guarantee the Mac picked the strongest or best AP.":
        "Mac 从一个 BSSID 切换到另一个的过程。SSID 相同并不保证 "
        "Mac 选中了最强或最合适的 AP。",
    "A simple 0-100 guide, not a standard. It rewards strong RSSI, good "
    "SNR, cleaner bands, and quieter channels, and penalizes weak signal, "
    "busy channels, open networks, and security mismatches. A better "
    "candidate is shown only when the same SSID scores clearly higher.":
        "一个 0-100 的简易参考分，不是标准。RSSI 强、SNR 好、"
        "频段干净、信道空闲会加分；信号弱、信道拥挤、开放网络、"
        "加密类型不一致会扣分。只有同名 SSID 候选明显更高时才会显示。",
    "Esc or b to close": "Esc 或 b 关闭",
    "↑/↓/PgUp/PgDn to scroll  ·  Esc or b to close":
        "↑/↓/PgUp/PgDn 翻屏  ·  Esc 或 b 关闭",
    "↑/↓/PgUp/PgDn to scroll  ·  Esc or ? to close":
        "↑/↓/PgUp/PgDn 翻屏  ·  Esc 或 ? 关闭",

    # ---- Basics modal: link health ----
    "Latency / RTT": "延迟 / RTT",
    "Loss": "丢包",
    "Jitter": "抖动",
    "WAN reachability": "WAN 可达性",
    "Round-trip time of a probe packet to the gateway (ICMP ping) and "
    "to a public DNS server (TCP/53 connect). Under 50 ms feels snappy, "
    "100–200 ms is OK for most things, > 300 ms hurts video calls.":
        "探测包到网关（ICMP ping）和到公共 DNS（TCP/53 连接）的往返时间。"
        "50 ms 以下很顺滑；100–200 ms 大多数场景能用；超过 300 ms "
        "视频通话会明显卡。",
    "Percentage of probes that did not come back inside the window. "
    "0 % is the only good number; even 1–2 % loss to the gateway is "
    "abnormal on a healthy LAN. WAN loss is more variable.":
        "在采样窗口内没回来的探测包比例。0% 是唯一让人放心的数字 —— "
        "健康内网即便 1–2% 也算异常。WAN 侧丢包波动更大。",
    "Variation in latency between consecutive probes. Calls and games "
    "feel choppy when jitter is high even if average latency is low.":
        "相邻探测之间的延迟变化幅度。即便平均延迟不高，抖动大时通话和"
        "游戏体验仍会卡顿。",
    "diting probes a public DNS server via TCP port 53 (not ICMP) "
    "because many resolvers block ping. A successful TCP handshake "
    "means the WAN path works even when ping is silent.":
        "diting 用 TCP 53 端口探测公共 DNS（不用 ICMP），因为很多 "
        "DNS 服务商会屏蔽 ping。TCP 握手成功就说明 WAN 通了，即便 "
        "ping 不响应。",

    # ---- Basics modal: RF environment ----
    "σ (sigma)": "σ（标准差）",
    "Stir / 扰动": "Stir / 扰动",
    "Co-located vs spatial channel": "同位 AP 与邻信道 AP",
    "Standard deviation of RSSI over a short window. A still room has "
    "low σ (signal barely changes); people walking around or doors "
    "opening push σ up. diting uses σ as the substrate for the "
    "Stir / Environment monitor.":
        "短窗口内 RSSI 的标准差。安静的房间 σ 很低（信号几乎不变）；"
        "人走动、开关门会把 σ 推高。diting 用它作为环境扰动监测的基础。",
    "An event fired when current σ exceeds the AP's running baseline "
    "by ≥3× and clears 5 dB on its own. 'High confidence' if two or "
    "more nearby APs see the spike at the same time; 'medium' alone.":
        "当前 σ 超过该 AP 滚动基线的 ≥3 倍且自身 ≥5 dB 时触发的事件。"
        "如果同一时刻两台及以上邻近 AP 都看到尖峰，标记为「高置信」；"
        "单 AP 单独触发时是「中等」。",
    "Same-room APs (RSSI ≥ −60) form a redundancy group: a stir on "
    "two of them at once gets upgraded to high confidence. Far APs "
    "(RSSI −60 to −85) each act as an independent spatial 'lane'. "
    "Below −85 dBm an AP is too noisy to draw conclusions from.":
        "同房间 AP（RSSI ≥ −60）组成冗余组：两台同时报扰动时会被升级"
        "为「高置信」。较远 AP（−60 到 −85 dBm）各自作为独立的空间「通道」。"
        "弱于 −85 dBm 的 AP 太嘈杂，从中得不出可靠结论。",
    "Stir is correlation, never presence": "扰动是相关性，不是「有人」",
    "A stir says 'something in the RF environment changed' — it does "
    "NOT say 'a person walked by'. A passing person, a neighbour AP "
    "rebooting, your phone refreshing a background scan, and a "
    "moving curtain all produce the same σ spike. Treat the signal "
    "as a hint to look, not a claim about who or what.":
        "扰动事件说的是「RF 环境变了」，不是「有人路过」。路过的人、"
        "重启的邻居 AP、你手机做后台扫描、挪动的窗帘——都会产生同样的"
        " σ 尖峰。把这个信号当成「值得看一眼」的提示，不要当作是谁、"
        "是什么的判断。",

    # ---- Basics modal: BLE ----
    "BSSID rotation / merged N": "BSSID 轮换 / 合并 N",
    "Connected vs Advertising": "已连接 与 正在广播",
    "iBeacon / Eddystone / Tile": "iBeacon / Eddystone / Tile",
    "Find My target / AirTag": "Find My 目标 / AirTag",
    "AirDrop / Hotspot / Watch pairing": "AirDrop / 热点 / Watch 配对",
    "Privacy-preserving devices (most modern phones, AirPods) rotate "
    "their BLE identifier every ~15 min. diting's fuzzy merger "
    "groups rotations of the same vendor + name + signal range as "
    "one row tagged '(merged N)' so the list does not balloon.":
        "保护隐私的设备（多数现代手机、AirPods）每 ~15 分钟轮换一次 "
        "BLE 标识。diting 的模糊合并器把同厂商 + 同名称 + 同信号区间的"
        "轮换实例归为一行，标记为「合并 N」，避免列表爆炸。",
    "Connected: peripherals you're actively using (keyboard, AirPods). "
    "These come from the system Bluetooth stack and rarely change. "
    "Advertising: every device broadcasting nearby; updates every 2 s.":
        "已连接：正在使用的外设（键盘、AirPods 等），来自系统蓝牙栈，"
        "变化很少。正在广播：附近所有发广播包的设备，每 2 秒刷新。",
    "Standardised public-format BLE broadcasts. iBeacon and Eddystone "
    "are commercial location beacons; Tile is a tracker. diting "
    "labels them by parsing the public protocol fields, not by guess.":
        "标准化的公开格式 BLE 广播。iBeacon 和 Eddystone 是商用位置信标，"
        "Tile 是物品追踪器。diting 通过解析公开协议字段识别，不是猜测。",
    "Apple Find My broadcasts. AirTag-class hardware never carries a "
    "name (privacy by design). AirPods and Apple Watch broadcast the "
    "same Find My beacon when away from their owner but DO carry a "
    "name — diting uses the name as the AirTag-vs-rest tiebreaker.":
        "苹果 Find My 广播。AirTag 类硬件按设计绝不带名称（隐私需求）。"
        "AirPods 和 Apple Watch 远离主人时会发送同样的 Find My 信标，"
        "但会携带设备名 —— diting 用 name 是否存在区分二者。",
    "Apple Continuity protocol broadcasts. diting parses the "
    "manufacturer-data type byte to label what intent the device is "
    "broadcasting (AirDrop transfer, Personal Hotspot, Watch unlock "
    "pairing, etc.) — answers 'why is this Apple device chirping?'.":
        "苹果 Continuity 协议广播。diting 解析 manufacturer-data 的 "
        "type 字节，标出设备在广播什么动作（AirDrop 传输、个人热点、"
        "Watch 解锁配对 等）——回答「这台苹果设备到底在嚷什么？」。",
    "(anonymous) vs (unknown)": "(匿名) 与 (未知)",
    "(anonymous) means the broadcast carries zero identifying info — "
    "no manufacturer ID, no service UUIDs, no name. There is nothing "
    "to look up; the device is a privacy beacon by design. (unknown) "
    "means there IS some data but the lookup chain abstained — that "
    "row is actionable: a missing OUI / member UUID / name pattern.":
        "(匿名) 表示广播里完全没有可识别字段——没有 manufacturer ID、"
        "没有服务 UUID、没有名称，本身就是按设计的隐私信标，没东西可查。"
        "(未知) 表示有一些数据但查找链路放弃了识别——这种行是可改进的："
        "缺一个 OUI、缺一个 member UUID、或者缺一条 name pattern。",
    "Familiarity": "熟悉度",
    "How often diting has seen this device / AP before, keyed on an "
    "authoritative signal (payload / OUI / MAC), never a spoofable "
    "name: first_time, occasional, habitual, returning. Your everyday "
    "environment scores high and is suppressed so only genuine change "
    "surfaces.":
        "diting 此前见过这台设备 / AP 的频度，依据权威信号（payload / "
        "OUI / MAC）判定，绝不使用可伪造的名称：first_time、occasional、"
        "habitual、returning。你的日常环境得分高、会被压制，只让真正的"
        "变化浮现。",
    "INSIGHT": "INSIGHT（洞察）",
    "A synthesized operational finding diting derives from the raw "
    "event stream — an unfamiliar device cluster nearby, repeated "
    "disconnects, packet loss, latency without loss (jitter), or AP "
    "band-steering. Ranked by salience so the ambient norm stays quiet.":
        "diting 从原始事件流中合成出的运行层面发现——附近一簇陌生设备、"
        "反复断连、丢包、有延迟但无丢包（抖动）、或 AP 频段引导。按重要性"
        "排序，让日常环境保持安静。",
    "THREAT": "THREAT（威胁）",
    "A defensive-security finding (shown red): evil-twin (same SSID on "
    "a different-vendor AP), deauth-storm (rapid forced disconnects), "
    "follows-you (an unfamiliar device that stayed with you across "
    "locations), or security-downgrade (a familiar SSID re-joined on a "
    "weaker cipher). A hint to investigate, not a verdict.":
        "一项防御性安全发现（红色显示）：evil-twin（同 SSID、不同厂商的 "
        "AP）、deauth-storm（短时间内大量强制断连）、follows-you（一台"
        "陌生设备跨地点一直跟着你）、或 security-downgrade（熟悉的 SSID "
        "以更弱的加密重新接入）。它是值得排查的线索，不是定论。",

    # ---- v0.7.0 Diagnostics rows: Link / Environment ----
    "Link  ": "链路  ",
    "Environment  ": "环境  ",
    "stable": "稳定",
    "active": "活跃",
    "quiet": "安静",
    # RFStirEvent confidence enum — rendered after σ in the events modal
    # (`σ 13.9 dB · medium` → `σ 13.9 dB · 中`). Surfaced by tui-audit.
    "high": "高",
    "medium": "中",
    "low": "低",
    "σ {db} dB / {n}s": "σ {db} dB / {n}s",
    "{loss}% loss": "丢包 {loss}%",
    "WAN {ms} ms": "WAN {ms} ms",
    "jitter {ms} ms": "抖动 {ms} ms",
    "WAN unreachable": "WAN 不可达",
    "(no ICMP reply)": "(ICMP 无响应)",
    "WAN n/a (DNS == gateway)": "WAN n/a (DNS = 网关)",
    "WAN n/a": "WAN n/a",
    "(measuring...)": "(测量中…)",
    "last event {n}s ago": "上次事件 {n}s 前",
    "[ROAM]": "[漫游]",
    "[STIR]": "[扰动]",
    "[LATENCY]": "[延迟]",
    "[LOSS]": "[丢包]",
    "[LINK]": "[链路]",
    # BLE / Bonjour / LAN transition tags
    "[BLE]": "[BLE]",
    "[BJ]": "[BJ]",
    "[LAN]": "[LAN]",
    "device seen: ": "设备出现：",
    "device left: ": "设备消失：",
    "service seen: ": "服务出现：",
    "service left: ": "服务消失：",
    "host seen: ": "主机出现：",
    "host left: ": "主机消失：",
    " moved ": " 换地址 ",
    "bonjour": "Bonjour",
    "lan": "LAN",
    "RF stir at {location}": "{location} 处 RF 扰动",
    # SSID enrichment for Wi-Fi event lines
    # (wifi-event-ssid-and-name-enrichment).
    "SSID: {ssid}": "SSID：{ssid}",
    "SSID: {prev} -> {new}": "SSID：{prev} → {new}",
    "SSID {ssid}": "SSID {ssid}",
    "{target} latency spike: {ms} ms": "{target} 延迟尖峰：{ms} ms",
    "{target} loss burst: {loss}%": "{target} 丢包风暴：{loss}%",
    "associated to {ssid}": "已连接至 {ssid}",
    "disassociated": "已断开",
    "Events ({n})": "事件 ({n})",
    "  filter: {mode}": "  过滤：{mode}",
    "all": "全部",
    "roam": "漫游",
    "link": "链路",
    "stir": "扰动",
    "latency": "延迟",
    "loss": "丢包",
    # ---- Scenes (title-bar chip + report headers) ----
    "home": "家",
    "office": "公司",
    "public": "公共",
    "audit": "排查",
    "[{scene}]": "[{scene}]",
    "--scene requires a value ({names})":
        "--scene 需要一个值（{names}）",
    "unsupported scene: {raw!r}; must be one of {names}":
        "不支持的场景：{raw!r}；可选项：{names}",
    "auto-detected scene: {scene} ({reason})":
        "自动识别场景：{scene}（{reason}）",
    "pinned scene: {scene} (matched {key} in scenes.yaml)":
        "锁定场景：{scene}（scenes.yaml 命中 {key}）",
    "gateway MAC {mac}": "网关 MAC {mac}",
    "{security} auth": "{security} 认证",
    "{count} BSSIDs visible": "可见 {count} 个 BSSID",
    "no enterprise auth, sparse BSSID surface": "无企业认证，周边 BSSID 稀疏",
    "on": "开",
    "off": "关",
    "Per-AP σ baseline": "各 AP 环境稳定度",
    "σ = RSSI stddev; current σ > baseline ×{ratio} (≥{floor} dB) fires [STIR]":
        "σ 是 RSSI 标准差；当前 σ 超过基线 ×{ratio}（且 ≥{floor} dB）时报告 [扰动]",
    "AP": "AP",
    "mode": "模式",
    "baseline σ": "基线 σ",
    "current σ": "当前 σ",
    "RSSI": "RSSI",
    "status": "状态",
    "co-located": "同位",
    "spatial channel": "邻信道",
    "ignored": "忽略",
    "stirring": "扰动",
    "({n} APs still collecting samples)":
        "({n} 个 AP 仍在采集样本)",
    "Last hour σ sparkline": "最近一小时 σ 走势",
    "data ~{n}m": "数据 ~{n}m",
    "(σ history outside the last hour)":
        "(无最近一小时内的 σ 历史)",
    "Press 1/2/3/4/5/6/7/0 to filter; m or Esc to close":
        "按 1/2/3/4/5/6/7/0 切换过滤；m 或 Esc 关闭",
    "Filter: 1:roam 2:stir 3:lat 4:link 5:ble 6:bj 7:lan 8:insight 0:all · Esc":
        "筛选：1:漫游 2:扰动 3:延迟 4:链路 5:BLE 6:BJ 7:LAN 8:洞察 0:全部 · Esc",
    "insights": "洞察",
    "[NET]": "[网络]",
    "network changed: {prev} → {new}": "网络已切换：{prev} → {new}",
    "via {trace}": "来源 {trace}",
    "model": "型号",
    "macOS": "macOS",
    "firmware": "固件",
    "device MAC": "设备 MAC",

    # ---- Calibration CLI ----
    "Calibrating environment baseline ({n}s remaining)...":
        "正在采集基线（剩余 {n}s）…",
    "Baseline saved to {path}": "基线已保存至 {path}",
    "Calibration cancelled.": "已取消采集。",
    "No samples captured — leave the radio on a single network and retry.":
        "未采集到样本 —— 保持连在同一个网络后重试。",
    # ---- companion subcommand ----
    "Companion pairing — scan this in diting-mobile:":
        "Companion 配对 —— 在 diting-mobile 里扫描：",
    "Replaced the existing pairing.": "已替换原有配对。",
    "relay:   {url}": "relay：   {url}",
    "channel: {channel}": "channel：{channel}",
    "Saved to {path} (git-ignored — keep it secret).":
        "已保存到 {path}（git 忽略 —— 请妥善保密）。",
    "Not paired. Run `diting companion pair` to begin.":
        "尚未配对。运行 `diting companion pair` 开始。",
    "Paired — channel {channel}": "已配对 —— channel {channel}",
    "last sequence: {n}": "最新序号：{n}",
    "Forwarding runs while `diting` or `diting stream` is active.":
        "`diting` 或 `diting stream` 运行时即开始转发。",
    "Unpaired.": "已解除配对。",
    "Not paired; nothing to remove.": "未配对；无需移除。",
    "companion: on": "companion：开",
    "companion: unpaired": "companion：已解绑",
    "companion: {n} queued": "companion：{n} 待发",
    "companion: {d} dropped": "companion：丢弃 {d}",
    "companion: {n} queued, {d} dropped": "companion：{n} 待发，丢弃 {d}",
    " · relay unreachable": " · relay 不可达",
    # ---- companion: push notification summaries (shown on the phone) ----
    "BLE nearby: {name}": "蓝牙在附近：{name}",
    "New service: {name}": "新服务：{name}",
    "New on Wi-Fi: {name}": "Wi-Fi 新设备：{name}",
    "{name} moved to {ip}": "{name} 换到 {ip}",
    "Roamed to {bssid}": "已漫游到 {bssid}",
    "Connected: {ssid}": "已连接：{ssid}",
    "Disconnected": "已断开",
    "Latency spike on {target}: {ms} ms": "{target} 延迟突增：{ms} ms",
    "Packet loss on {target}: {pct}%": "{target} 丢包：{pct}%",
    "RF stir at {loc}": "{loc} 射频扰动",
    "Network changed → {ip}": "网络已切换 → {ip}",
    # ---- companion: in-TUI pairing modal ----
    "Companion": "桌面联动",
    "Re-pair": "重新配对",
    "Unpair": "解除配对",
    "Companion — scan in diting-mobile": "桌面联动 —— 用 diting-mobile 扫码",
    "Forward this Mac's events to your phone — read them anywhere.":
        "把这台 Mac 的事件转发到手机，随时随地查看。",
    "channel: ": "通道：",
    "relay: ": "中继：",
    "r re-pair · u unpair · esc close": "r 重新配对 · u 解除配对 · esc 关闭",
    # Connected-phone count on the pairing screen (show-paired-mobile-count).
    "checking connections…": "检查连接中…",
    "No devices connected": "暂无设备连接",
    "1 device connected": "1 台设备已连接",
    "{n} devices connected": "{n} 台设备已连接",
    "Can't confirm connections": "无法确认连接数",
    "companion: unknown action {action!r} (use pair / status / unpair / camera)":
        "companion：未知动作 {action!r}（可用 pair / status / unpair / camera）",
    "companion: unknown option {opt!r}": "companion：未知参数 {opt!r}",
    "companion pair: --relay requires a URL": "companion pair：--relay 需要传入 URL",
    "companion pair: {msg}": "companion pair：{msg}",
    "remote camera: on": "远程摄像头：开",
    "remote camera: off": "远程摄像头：关",
    "Remote camera: on": "远程摄像头：开启",
    "Remote camera: off": "远程摄像头：关闭",
    "Not paired. Run `diting companion pair` first.":
        "尚未配对。请先运行 `diting companion pair`。",
    "Remote camera disabled.": "已关闭远程摄像头。",
    "Testing camera access (a permission prompt may appear)…":
        "正在测试摄像头访问（可能会弹出权限提示）…",
    "warning: ignoring corrupt companion state ({err})":
        "警告：忽略损坏的 companion 状态文件（{err}）",
    "Corrupt companion state ({err}). Run `diting companion unpair` "
    "or `diting companion pair` to reset.":
        "companion 状态文件损坏（{err}）。请运行 `diting companion unpair` "
        "或 `diting companion pair` 重置。",
    "Camera access {status}. Grant it in System Settings → "
    "Privacy & Security → Camera, then retry.":
        "摄像头访问{status}。请在「系统设置 → 隐私与安全性 → 摄像头」中授权后重试。",
    "Camera test capture failed ({status}). Check that the camera "
    "is available and not blocked by another app, then retry.":
        "摄像头测试采集失败（{status}）。请确认摄像头可用且未被其他应用占用，然后重试。",
    "capture start: output path is a directory: {path}":
        "capture start：输出路径是一个目录：{path}",
    "The installed helper is out of date (no camera support). "
    "Rebuild it with `make helper` (or reinstall diting), then retry.":
        "已安装的 helper 版本过旧（不支持摄像头）。请用 `make helper` 重建"
        "（或重装 diting）后重试。",
    "Remote camera enabled ({w}×{h} test frame captured).":
        "已开启远程摄像头（已采集 {w}×{h} 测试帧）。",
    "companion camera: unknown action {action!r} (use on / off / status)":
        "companion camera：未知动作 {action!r}（可用 on / off / status）",
    "diting captures this Mac's camera ONLY when you start a "
    "session from your paired phone. The capture indicator light "
    "stays on the whole time; frames are end-to-end encrypted.":
        "diting 只在你从配对手机发起会话时才采集这台 Mac 的摄像头。"
        "采集期间指示灯全程亮着；画面端到端加密。",
    # ---- companion camera: TUI control ----
    "Camera": "摄像头",
    "requesting access…": "正在请求权限…",
    "enabled": "已开启",
    "disabled": "已关闭",
    "helper out of date — run make helper": "helper 过旧 —— 请运行 make helper",
    "helper out of date — run diting setup": "helper 过旧 —— 请运行 diting setup",
    "access denied — grant Camera in System Settings":
        "权限被拒 —— 请在「系统设置 → 隐私与安全性 → 摄像头」中授权",
    "companion muted (--no-companion)": "桌面联动已静音（--no-companion）",
    "LAN scanner starting…": "局域网扫描器正在启动…",
    "Querying Bonjour services…": "正在查询 Bonjour 服务…",
    "Bonjour browser starting…": "Bonjour 发现服务正在启动…",
    "Press u again to confirm unpair · Esc cancels":
        "再按一次 u 确认解除配对 · Esc 取消",
    "Press r again to confirm re-pair · Esc cancels":
        "再按一次 r 确认重新配对 · Esc 取消",
    "↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close":
        "↑/↓ 上下条 · PgUp/PgDn 滚动 · Esc / i 关闭",
    "↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close · j to join":
        "↑/↓ 上下条 · PgUp/PgDn 滚动 · Esc / i 关闭 · j 连接",
    "↑/↓ prev/next · PgUp/PgDn scroll · Esc / i to close · "
    "j: Enterprise networks must be joined from the system Wi-Fi menu":
        "↑/↓ 上下条 · PgUp/PgDn 滚动 · Esc / i 关闭 · "
        "j：企业网需先从系统 Wi-Fi 菜单连接",
    "Rescanning Wi-Fi…": "正在重扫 Wi-Fi…",
    "Sweeping LAN…": "正在扫描局域网…",
    "Joining {ssid}…": "正在连接 {ssid}…",
    "UNAVAILABLE": "不可用",
    "diting stream: --sensors requires at least one sensor ({valid})":
        "diting stream：--sensors 至少需要一个传感器（{valid}）",
    "diting calibrate: --duration expects a duration like 300 or 5m (got {raw!r})":
        "diting calibrate：--duration 需要时长（如 300 或 5m，收到 {raw!r}）",
    "diting calibrate: --duration must be a positive duration (got {raw!r})":
        "diting calibrate：--duration 必须为正整数或正时长（收到 {raw!r}）",
    "Low SNR (< 18 dB): move closer to the AP or eliminate physical obstructions.":
        "SNR 偏低（< 18 dB）：请靠近 AP 或避开物理遮挡。",
    "Moderate SNR (18–24 dB): move closer or switch to a less crowded band for better stability.":
        "SNR 一般（18–24 dB）：靠近 AP 或切换到更空闲频段可提升稳定性。",
    "one-shot Wi-Fi / BLE / Bonjour / LAN scan":
        "单次扫描 Wi-Fi / BLE / Bonjour / 局域网",
    "room privacy, hidden-camera & gateway security checkup":
        "房间隐私、隐藏摄像头与网关安全体检",
    "guided Wi-Fi diagnostics (zoom / slow / roam)":
        "场景化 Wi-Fi 诊断（zoom / slow / roam）",
    "replay a saved JSONL capture with filters":
        "按条件回放已保存的 JSONL 采集日志",
    "manage diting-mobile pairing & remote camera":
        "管理 diting-mobile 配对与远程摄像头",
    "manage detached background capture sessions":
        "管理后台独立采集会话",
    "drive & verify macOS helper permissions":
        "引导并核验 macOS helper 权限",
    "check for and install the latest release":
        "检查并安装最新版本",
    "helper not found": "未找到 helper",
    "access {status}": "权限{status}",

    # ---- analyze CLI ----
    "diting analyse {path}": "diting 分析 {path}",
    "Time range: {start} → {end}  ({duration})":
        "时间范围：{start} → {end}  （{duration}）",
    # Inline labels in the RF-stir aggregates block. Trailing spacing
    # padding is left to the caller's f-string so the colon-spacing
    # stays consistent with the catalog key.
    "modes:": "模式：",
    "confidence:": "置信度：",
    "locations:": "位置：",
    "{n} min": "{n} 分钟",
    "{h}h {m}m": "{h}小时{m}分",
    "Total events: {n}": "事件总数：{n}",
    "Latest association: {ssid} @ {bssid}":
        "最近一次关联：{ssid} @ {bssid}",
    "Roam events: {n}  (band switch {b} / inter-AP {i})":
        "漫游事件：{n}  （频段切换 {b} / 跨 AP {i}）",
    "Disassociates: {n}": "断开次数：{n}",
    "RF stir events: {n}": "RF 扰动事件：{n}",
    "  σ range:     {lo} – {hi} dB  (median {p50})":
        "  σ 范围：    {lo} – {hi} dB  （中位 {p50}）",
    "Latency spikes: {n}  ({by})  peak {peak} ms":
        "延迟尖峰：{n}  （{by}）  峰值 {peak} ms",
    "Loss bursts: {n}  peak {pct}%":
        "丢包风暴：{n}  峰值 {pct}%",
    "Insights": "洞察",
    "TODO: ": "待办：",
    # ---- temporal / population analysis (enrich-temporal-analysis) ----
    "BLE arrivals": "BLE 到达",
    "RF stir": "RF 扰动",
    "packet loss": "丢包",
    "latency spikes": "延迟尖峰",
    "roams": "漫游",
    "BLE arrival rhythm": "BLE 到达节律",
    "BLE arrivals peak around {peak}:00 ({pk}/h) and bottom "
    "out around {quiet}:00 ({qt}/h). {shape}":
        "BLE 到达在 {peak}:00 前后达到峰值（{pk}/小时），在 {quiet}:00 "
        "前后最少（{qt}/小时）。{shape}",
    "The busiest {n} hours hold {pct}% of arrivals — a "
    "concentrated daily cycle (people arriving / leaving), "
    "not a flat background.":
        "最忙的 {n} 个小时占了 {pct}% 的到达 —— 是明显的日周期（人进进出出），"
        "不是平的背景噪声。",
    "Arrivals are spread fairly evenly across the day — a "
    "steady ambient churn rather than a clear arrival cycle.":
        "到达在一天里分布相当均匀 —— 是稳定的环境流动，而非清晰的到达周期。",
    "Treat the peak hours as your occupancy window; capture "
    "during one to see what is actually arriving.":
        "把峰值时段当作你的「有人」窗口；在其中一个时段开 --log 抓一次，看看到底是什么在到达。",
    "BLE dwell — foot-traffic vs residents": "BLE 停留 —— 人流 vs 常驻",
    "{n} departures: median dwell {p50}, 90th-pct {p90}. "
    "{trans} brief (<2 min), {ling} lingering, {res} "
    "resident (>30 min). {read}":
        "{n} 次离开：停留中位数 {p50}，90 分位 {p90}。{trans} 次短暂（<2 分钟），"
        "{ling} 次逗留，{res} 次常驻（>30 分钟）。{read}",
    "{pct}% of sightings were brief — high transient "
    "foot-traffic (devices passing through), not a stable "
    "resident population.":
        "{pct}% 的出现都很短暂 —— 是高人流（设备路过），不是稳定的常驻设备群。",
    "Most devices lingered — a stable resident population "
    "rather than pass-through traffic.":
        "大多数设备都逗留了 —— 是稳定的常驻设备群，而非路过的流量。",
    "Device population": "设备人口",
    "{n} distinct physical devices over the log (counted by "
    "stable identity, not the rotating BLE address). {res} "
    "were present across most of the span (fixtures / "
    "regulars); {passers} appeared in a single hour "
    "(pass-bys).{unk}":
        "整段日志里 {n} 台不同的物理设备（按稳定身份计数，而非滚动的 BLE 地址）。"
        "{res} 台贯穿了大部分时段（固定装置 / 常客）；{passers} 台只在某一个小时出现（过客）。{unk}",
    " {u} sightings had no stable identity and are excluded "
    "from the count.":
        " 另有 {u} 次出现没有稳定身份，未计入设备数。",
    "Activity during expected-quiet hours": "本应安静的时段有活动",
    "{pct}% of all events fell in the `{scene}` scene's "
    "expected-quiet window ({band}). Off-baseline timing "
    "is more noteworthy than the same activity in-hours.":
        "{pct}% 的事件落在 `{scene}` 场景本应安静的时段（{band}）。"
        "偏离基线的时间点，比同样的活动出现在正常时段更值得注意。",
    "Skim the overnight events: a device that is active "
    "when the space should be empty is worth identifying.":
        "扫一眼夜间的事件：在本该空无一人时还在活动的设备，值得弄清楚是什么。",
    "Signals coinciding in time": "信号在时间上重合",
    "{label} concentrated in the busy BLE-arrival hours "
    "({hours}) — {frac}% of it fell when arrivals were "
    "above the daily median. A shared timing is a "
    "hypothesis, not a cause: e.g. loss / latency rising "
    "as devices arrive points to airtime contention "
    "during the busy window.":
        "{label} 集中在 BLE 到达繁忙的时段（{hours}）—— 其中 {frac}% 发生在"
        "到达量高于当日中位数的时候。时间重合是一个假设，不是因果：例如随着设备到达"
        "而上升的丢包 / 延迟，指向繁忙窗口里的空口争用。",
    "Capture with --log during {hours} and re-analyze to "
    "test whether the signals are actually linked.":
        "在 {hours} 用 --log 抓一段再分析，验证这些信号是否真的相关。",
    "Temporal & population": "时序与人口",
    "  BLE rhythm   peak {peak}:00 ({pk}/h) · quiet {quiet}:00 "
    "({qt}/h)":
        "  BLE 节律    峰值 {peak}:00（{pk}/h）· 谷值 {quiet}:00（{qt}/h）",
    "  Population   {n} devices · {res} resident · {passers} "
    "pass-by":
        "  人口        {n} 台设备 · {res} 常驻 · {passers} 过客",
    "  Dwell        p50 {p50} · p90 {p90} · {trans} brief / "
    "{ling} lingering / {res} resident":
        "  停留        p50 {p50} · p90 {p90} · {trans} 短暂 / "
        "{ling} 逗留 / {res} 常驻",
    "  Co-peaks     {joined}": "  共峰        {joined}",

    "Empty log": "空日志",
    "No JSONL events parsed. Is diting still writing? "
    "Check the path and that the producer is running.":
        "未解析到 JSONL 事件。diting 还在写吗？"
        "检查路径以及生产端是否还在运行。",
    "Re-run with --log on a session that produces events.":
        "用 --log 重启一次能产生事件的会话再分析。",

    "Timezone mismatch in log": "日志时区错位",
    "Adjacent events span an exact-hour gap, which usually "
    "means producer wrote some timestamps as local time "
    "labelled UTC. Versions before the timestamp fix had "
    "this bug.":
        "相邻事件之间隔了整数小时，通常是生产端把本地时间"
        "标成了 UTC。时间戳 bug 修复之前的版本会出现这个问题。",
    "Update diting and re-record. Existing data is still "
    "usable but cross-timezone analysis may misorder events.":
        "升级 diting 后重新记录。已有数据仍然可读，"
        "但跨时区分析时事件顺序可能会乱。",

    "All stir events medium-confidence": "全部扰动事件均为中等置信",
    "Every RF stir landed at medium confidence and on one "
    "AP location ({n} events). With only one co-located AP "
    "diting cannot upgrade events to high confidence — "
    "redundancy fusion needs ≥2 APs in the same room.":
        "全部 {n} 条 RF 扰动均为中等置信，且都来自同一台 AP。"
        "只有一台同位 AP 时，diting 没法升级到高置信 —— "
        "冗余融合需要同房间至少 2 台 AP。",
    "If you want richer presence detection, add a second "
    "AP in the same area on a different channel. Keep your "
    "existing per-floor layout for coverage; add a near "
    "duplicate only where you want the disambiguation.":
        "想要更强的扰动识别，可以在同区域加一台不同信道的 AP。"
        "现有每层一台的部署保留以保覆盖；只在想要更精确判断的"
        "区域增加一台近重叠 AP。",

    "Sustained RF activity": "持续性 RF 活动",
    "{n} stir events with median σ {sigma} dB (range "
    "{lo}–{hi}). Long runs at a similar σ suggest "
    "ongoing motion rather than isolated spikes.":
        "{n} 条扰动事件，σ 中位 {sigma} dB（范围 {lo}–{hi}）。"
        "σ 长时间维持在相近水平，更像是持续活动而非孤立尖峰。",

    "Latency spikes without loss": "延迟尖峰但无丢包",
    "{n} latency spikes fired with zero loss bursts. "
    "Single RTT spikes (router/CPU busy, transient queue, "
    "scan overlap) are different from sustained packet "
    "loss; this set looks like jitter, not link failure.":
        "{n} 次延迟尖峰，丢包风暴为 0。单次 RTT 尖峰"
        "（路由器 CPU 忙、瞬时队列、扫描叠加）与持续性"
        "丢包不是一回事；这批数据看起来是抖动，不是链路故障。",
    "If spikes correlate with stir bursts, the AP may be "
    "doing background scans during high airtime. Disable "
    "auto-channel or lower BLE scan rate on the AP if "
    "available.":
        "如果尖峰与扰动事件在时间上吻合，AP 可能在高空中负载"
        "时跑后台扫描。可以在路由器上关掉自动选信道或降低 BLE "
        "扫描频率（如果支持）。",

    "Real packet loss observed": "出现真正的丢包",
    "{n} loss-burst events (peak {pct}%). This is sustained "
    "loss, not single-packet jitter — investigate before "
    "assuming a transient.":
        "{n} 次丢包风暴（峰值 {pct}%）。这是持续性丢包，"
        "不是单包抖动 —— 别简单当作瞬时问题。",
    "Check the gateway probe target separately from WAN. "
    "Gateway loss → LAN issue (cable, AP overload). WAN "
    "loss only → ISP / upstream issue.":
        "把网关探测和 WAN 探测分开看：网关有丢包 → 内网问题"
        "（线缆、AP 过载）；只有 WAN 丢包 → ISP / 上行问题。",

    "Repeated disassociations": "频繁断开重连",
    "{n} disassociate events. Repeated reconnects within "
    "one session usually mean weak signal at the edge of "
    "an AP's range, mixed PHY/MCS issues, or driver hand-"
    "off problems.":
        "{n} 次断开事件。一个会话里反复重连，通常是处在 AP "
        "覆盖边缘信号弱、PHY/MCS 不一致，或驱动切换有问题。",
    "Look at your roam events to see if the Mac is failing "
    "to find a target, then either move the second AP "
    "closer or enable 802.11k/v on the existing one.":
        "看看漫游事件，确认 Mac 是不是找不到漫游目标。如果是，"
        "要么把第二台 AP 挪近一点，要么在现有 AP 上启用 "
        "802.11k/v。",

    "Mostly band-switch roams": "主要是频段切换式漫游",
    "{n} roams of which {pct}% were band switches "
    "(2.4 ↔ 5 GHz on the same AP). Common sign of an "
    "AP doing aggressive band-steering; no action "
    "needed unless the Mac picks 2.4 too often.":
        "{n} 次漫游里 {pct}% 是频段切换（同一台 AP 的 2.4 ↔ 5 GHz）。"
        "通常是 AP 启用了 band-steering，不需要处理 —— 除非 Mac "
        "经常落到 2.4 GHz。",

    "Frequent inter-AP roams": "频繁跨 AP 漫游",
    "{n} roams, mostly across different APs. Either you "
    "are walking around the building, or APs nearby "
    "have similar enough RSSI that the Mac keeps "
    "switching between them.":
        "{n} 次漫游，主要是跨 AP 切换。要么你在楼里走动，"
        "要么相邻 AP 的 RSSI 太接近导致 Mac 反复切换。",
    "If you weren't moving, check whether two APs "
    "advertise the same SSID with overlapping coverage "
    "and similar TX power. Consider lowering one or "
    "splitting SSIDs.":
        "如果你没走动，看看是不是两台 AP 同 SSID 覆盖重叠"
        "且发射功率相近。可以调低其中一台的功率，或者拆 SSID。",

    "Short observation window": "观测窗口太短",
    "Log spans under 10 minutes. Heuristics that need "
    "trends (RSSI baselines, traffic patterns) will be "
    "noisy on this little data.":
        "日志覆盖不足 10 分钟。需要趋势的判定（RSSI 基线、"
        "流量模式）在这么少的数据上会很不稳。",
    "Re-run with --log over a longer session "
    "(an evening, a workday) for richer signal.":
        "用 --log 跑一个更长的会话（一晚上、一个工作日）以获得"
        "更丰富的数据。",

    "No specific insights — the session looks routine. "
    "Re-run with a longer log or a noisier environment for "
    "richer signal.":
        "没有特别的洞察 —— 会话看起来一切如常。"
        "可以用更长的日志或更嘈杂的环境再跑一次。",

    "diting analyze: no log file given and no "
    "diting-*.jsonl found in the current directory.\n"
    "Pass a path: diting analyze ~/wifi-20260507.jsonl":
        "diting analyze：没指定日志文件，当前目录也没有 "
        "diting-*.jsonl。\n"
        "请提供路径：diting analyze ~/wifi-20260507.jsonl",
    "diting analyze: file not found: {path}":
        "diting analyze：找不到文件：{path}",
    # agent-friendly-cli runtime errors
    "diting analyze: {flag} requires a directory argument":
        "diting analyze：{flag} 需要一个目录参数",
    "diting analyze: unknown flag {flag!r}":
        "diting analyze：未知选项 {flag!r}",
    "diting analyze: output path is not a directory: {path}":
        "diting analyze：输出路径不是目录：{path}",
    # cross-session render blocks (fix-analyze-cross-blocks)
    "Events by hour-of-day                  total: {n}":
        "按小时事件分布                          共 {n} 条",
    "most:": "最多：",
    "Day × hour heatmap (density)": "天 × 小时 热力图（密度）",
    "Mon": "周一", "Tue": "周二", "Wed": "周三", "Thu": "周四",
    "Fri": "周五", "Sat": "周六", "Sun": "周日",
    "Top networks by event volume                 (top 10)":
        "按事件量排名的网络                       （前 10）",
    "events": "条",
    "Daily trend ({n}-day window, with 7-day rolling avg)":
        "每日趋势（{n} 天窗口，含 7 天滚动均值）",
    "total": "合计",
    "Top contributors": "主要贡献来源",
    "  BSSID                              roam+stir":
        "  BSSID                              漫游+扰动",
    "  BLE device                         seen events":
        "  BLE 设备                           出现次数",
    "  LAN host                           dhcp rotations":
        "  LAN 主机                           DHCP 轮换",
    # analyze --for-llm bundle summary + scope + CLI errors (fix-analyze-output-zh)
    "✓ wrote {path}  ({kb:.1f} KB{suffix})":
        "✓ 已写入 {path}  （{kb:.1f} KB{suffix}）",
    # simplify-llm-bundle: single file + clipboard + provider-neutral guidance
    "✓ copied to clipboard": "✓ 已复制到剪贴板",
    "paste into any AI chat (it already has the prompt + the data):":
        "粘贴到任意 AI 聊天即可（已包含提示词 + 数据）：",
    "paste this file into any AI chat (it has the prompt + the data):":
        "把这个文件粘贴到任意 AI 聊天（已包含提示词 + 数据）：",
    "  … or any other capable chat — submit and read back.":
        "  …… 或任何其它有能力的聊天 —— 发送后看回复。",
    "also attach the raw event log to the same chat "
    "(too big for the clipboard):":
        "再把原始事件日志附到同一个聊天（太大，进不了剪贴板）：",
    "diting analyze: output path is a directory: {path}":
        "diting analyze：输出路径是一个目录：{path}",
    "diting analyze: {flag} requires a path argument":
        "diting analyze：{flag} 需要一个路径参数",
    # localize-llm-document: scene priors + scene_summary (LLM document follows --lang)
    "unknown (pre-scene-aware capture)": "未知（pre-scene-aware 抓取）",
    "small known network — novelty matters. Sparse RF, "
    "stable AP, ~10-15 BLE devices typical. Look for new "
    "identifiers and unexpected roams.":
        "小型已知网络 —— 新奇性重要。RF 稀疏、AP 稳定、通常 10-15 台 "
        "BLE 设备。关注新出现的标识符和意外的漫游。",
    "dense enterprise environment — baseline churn expected. "
    "50+ BLE devices, 100+ BSSIDs typical. Continuous Apple "
    "Continuity RPA rotation; roams every 5-15 min from AP "
    "density. Look for departures from this baseline, not "
    "the baseline itself.":
        "密集企业环境 —— 预期有基线流动。通常 50+ 台 BLE 设备、100+ 个 "
        "BSSID。Apple Continuity RPA 持续轮换；因 AP 密集每 5-15 分钟"
        "漫游一次。关注偏离这个基线的地方，而不是基线本身。",
    "hostile shared WiFi — cardinality is noise. Cafe / "
    "train / plane / public hotspot. Almost every identifier "
    "is a passer-by. LAN-side hosts are untrusted strangers. "
    "Treat per-identifier ranks as noise; aggregate counts "
    "and timing are still meaningful.":
        "充满敌意的共享 WiFi —— 基数即噪声。咖啡馆 / 火车 / 飞机 / 公共"
        "热点。几乎每个标识符都是过客。LAN 侧主机是不可信的陌生人。把按"
        "标识符的排名当作噪声；聚合计数和时间仍然有意义。",
    "raw capture — no filtering applied. User is actively "
    "investigating (security research / device debug / "
    "forensics). Every event in the log is intentional. "
    "Treat ephemeral identifiers and short-lived signals "
    "as potentially meaningful.":
        "原始抓取 —— 未做任何过滤。用户在主动调查（安全研究 / 设备调试 "
        "/ 取证）。日志里每个事件都是有意为之。把短暂的标识符和短命的"
        "信号都视为可能有意义。",
    "✓ wrote {path}  ({kb:.1f} KB)":
        "✓ 已写入 {path}  （{kb:.1f} KB）",
    ", anonymized": "，已匿名化",
    "to analyze with an LLM:": "用 LLM 分析：",
    "  1. open https://claude.ai or chat.openai.com":
        "  1. 打开 https://claude.ai 或 chat.openai.com",
    "  2. drag-drop the report.md file into the chat":
        "  2. 把 report.md 拖进聊天窗口",
    "  3. paste the contents of prompt.txt":
        "  3. 粘贴 prompt.txt 的内容",
    "  4. submit": "  4. 发送",
    "(if you're pasting into a public LLM and want to scrub identifiers, re-run with --anonymize)":
        "（若要粘进公共 LLM 并想抹掉标识符，加 --anonymize 重新运行）",
    "anonymization mapping (keep this private — do NOT paste):":
        "匿名化映射（请保密 —— 不要粘贴）：",
    "Scope: {files} files · {span} · --since {since}":
        "范围：{files} 个文件 · {span} · --since {since}",
    "diting analyze: --since requires a duration argument (e.g. --since 7d)":
        "diting analyze：--since 需要一个时长参数（例如 --since 7d）",
    "diting analyze: invalid --since value: {exc}":
        "diting analyze：无效的 --since 值：{exc}",
    "diting scan: invalid --duration value: {exc}":
        "diting scan：无效的 --duration 值：{exc}",
    "diting stream: invalid --duration value: {exc}":
        "diting stream：无效的 --duration 值：{exc}",
    "  error: {msg}":
        "  错误：{msg}",
    "  {n} result(s)":
        "  {n} 个结果",
    "BLE sensor requested but no helper with ble-scan is available; continuing without BLE":
        "请求了 BLE 传感器，但没有可用的带 ble-scan 的 helper；继续运行但不含 BLE",
    "mDNS/Bonjour unavailable: {err}":
        "mDNS/Bonjour 不可用：{err}",
    "diting stream: unknown sensor {tok!r}; valid: {valid}":
        "diting stream：未知传感器 {tok!r}；有效值：{valid}",
    "capture start: --name is required":
        "capture start：必须提供 --name",
    "capture start: {msg}": "capture start：{msg}",
    "capture start: invalid --duration: {msg}": "capture start：无效的 --duration：{msg}",
    "capture start: output directory does not exist: {path}": "capture start：输出目录不存在：{path}",
    "capture status: --name is required":
        "capture status：必须提供 --name",
    "capture stop: --name or --all is required":
        "capture stop：必须提供 --name 或 --all",
    "capture tail: --name is required":
        "capture tail：必须提供 --name",
    "capture tail: -n expects an integer":
        "capture tail：-n 需要一个整数",
    "capture: {msg}":
        "capture：{msg}",
    "capture: unknown action {action!r} (use start / list / status / stop / tail)":
        "capture：未知动作 {action!r}（可用 start / list / status / stop / tail）",
    "started session {name} (pid {pid})":
        "已启动会话 {name}（pid {pid}）",
    "  capture: {path}":
        "  捕获文件：{path}",
    "(no capture sessions)":
        "（没有捕获会话）",
    "(nothing running to stop)":
        "（没有运行中的会话可停止）",
    "stopped {name}":
        "已停止 {name}",
    "session {name}: {status}":
        "会话 {name}：{status}",
    "diting setup: {msg}":
        "diting setup：{msg}",
    "diting setup: the helper is not in an .app bundle, so the macOS prompts cannot be triggered. Reinstall the helper bundle.":
        "diting setup：helper 不在 .app bundle 里，无法触发 macOS 权限弹窗。请重新安装 helper bundle。",
    "All required permissions are already granted.":
        "所需权限均已授予。",
    "Setting up macOS permissions for diting's helper.":
        "正在为 diting 的 helper 设置 macOS 权限。",
    "Click Allow on each prompt as it appears (one at a time).":
        "弹窗逐个出现时，请逐个点击 Allow。",
    "(Ctrl+C to stop.)":
        "（Ctrl+C 可停止。）",
    "✓ all required permissions granted.":
        "✓ 所需权限均已授予。",
    "note: Notifications grant could not be verified (older helper).":
        "注意：无法验证通知权限（helper 版本较旧）。",
    "note: Notifications not granted — `--notify` alerts stay silent until you enable it.":
        "注意：通知权限未授予 —— 在你启用之前 `--notify` 提醒不会响。",
    "{label} looks denied — macOS will not prompt again.":
        "{label} 似乎被拒绝 —— macOS 不会再次弹窗。",
    "Opening System Settings → Privacy & Security → {label}.":
        "正在打开 系统设置 → 隐私与安全性 → {label}。",
    "Enable diting-tianer there, then re-run `diting setup`.":
        "在那里启用 diting-tianer，然后重新运行 `diting setup`。",
    "diting update: {msg}":
        "diting update：{msg}",
    "diting {current} is already the latest release.":
        "diting {current} 已是最新版本。",
    "update available: {current} → {latest}":
        "有可用更新：{current} → {latest}",
    "Run `diting update` (without --check) to install it.":
        "运行 `diting update`（不加 --check）即可安装。",
    "note: this looks like a source checkout; update installs the "
    "released binary to ~/.local/bin.":
        "注意：当前看起来是源码检出；update 会把发布版二进制安装到 ~/.local/bin。",
    "updating diting to {latest} …":
        "正在将 diting 更新到 {latest} …",
    "Run `diting setup` in an interactive terminal to grant the missing permissions.":
        "在交互式终端里运行 `diting setup` 以授予缺失的权限。",
    "Stopped. Re-run `diting setup` to finish granting.":
        "已停止。重新运行 `diting setup` 完成授权。",
    "Timed out waiting for grants. Current state:":
        "等待授权超时。当前状态：",
    "Re-run `diting setup` after granting, or use the System Settings steps above.":
        "授权后重新运行 `diting setup`，或按上面的系统设置步骤操作。",
    "not granted":
        "未授予",
    "unknown":
        "未知",
    "--ble-presence-gate requires a duration (e.g. --ble-presence-gate 5s)":
        "--ble-presence-gate 需要一个时长（例如 --ble-presence-gate 5s）",
    "--ble-presence-gate: invalid duration {raw!r}: {exc}":
        "--ble-presence-gate：无效时长 {raw!r}：{exc}",
    "warning: DITING_BLE_PRESENCE_GATE={env!r} is not a valid duration; using scene default {default}s":
        "警告：DITING_BLE_PRESENCE_GATE={env!r} 不是有效时长；使用场景默认 {default}s",
    "warning: DITING_LAN_PROBE={raw!r} is not '0' or '1'; using scene default ({default})":
        "警告：DITING_LAN_PROBE={raw!r} 不是 '0' 或 '1'；使用场景默认（{default}）",
    "Network change(s) detected": "检测到网络切换",
    "{n} gateway-IP transition(s) during this session: "
    "{moves}. Treat per-network statistics separately — "
    "stir / latency / loss aggregates pre and post a "
    "network change describe physically different APs.":
        "本次会话出现 {n} 次网关 IP 切换：{moves}。"
        "网络切换前后的 stir / 延迟 / 丢包应分段统计 —— "
        "它们对应的是物理上不同的 AP。",
    "Loss bursts may be probing a stale gateway":
        "丢包风暴可能在探测过期网关",
    "All {n} loss-burst events target {ip}, even though "
    "the session crossed {roams} roam(s). Pre-0.7.0 "
    "versions had a bug where LatencyPoller did not "
    "refresh after a network change, so the probe kept "
    "pinging the previous network's gateway. The flood "
    "of loss bursts is then a measurement artifact, not "
    "real link degradation.":
        "{n} 次丢包风暴全都在探测 {ip}，但会话期间发生了 "
        "{roams} 次漫游。0.7.0 之前的版本有 bug：网络切换后 "
        "LatencyPoller 不会刷新，会一直 ping 旧网关。这种"
        "情况下大量丢包风暴是测量假阳性，不是真正的链路退化。",
    "Update diting and re-record. Post-fix the "
    "LatencyPoller rebuilds on every gateway-IP change "
    "and emits an explicit network_change event.":
        "升级 diting 后重新记录。修复版本会在每次网关 IP 变化"
        "时重建 LatencyPoller，并显式发出 network_change 事件。",

    # ---- wifi-connect-from-detail ----
    # The Wi-Fi detail modal's `j` binding and the JoinConfirmScreen
    # surface text. Saved-Keychain joins go through silently, so the
    # only user-facing strings are the confirm modal, the outcome
    # notifies, the `(joining…)` annotation, and the detail-modal
    # footer line.
    "Join": "加入",
    "Switch to {ssid}?": "切换到 {ssid}？",
    "Current Wi-Fi will disconnect for ~2-5 s. "
    "Open TCP connections (SSH, calls, transfers) "
    "on the current IP will reset.":
        "当前 Wi-Fi 会断开约 2–5 秒。当前 IP 上的 TCP 连接"
        "（SSH、通话、上传下载）会被强制重置。",
    "Joined {ssid}": "已加入 {ssid}",
    "Joined {ssid} · password saved to Keychain":
        "已加入 {ssid}·密码已写入 Keychain",
    "Wrong password for {ssid}": "{ssid} 密码错误",
    "Cancelled join of {ssid}": "已取消加入 {ssid}",
    "Cannot join {ssid}: Enterprise / 802.1X networks "
    "must be joined from the system Wi-Fi menu first; "
    "diting can use the saved credential afterwards.":
        "无法加入 {ssid}：企业 / 802.1X 网络请先用系统 Wi-Fi "
        "菜单加入一次，后续 diting 才能用保存的凭据。",
    "{ssid} is no longer in range": "{ssid} 已不在扫描范围内",
    "Join failed: {message}": "加入失败：{message}",
    "(joining…)": "（加入中…）",
    "Esc / i to close · j to join":
        "Esc / i 关闭 · j 加入",
    "Esc / i to close · j: join — Enterprise networks "
    "must be joined from the system Wi-Fi menu":
        "Esc / i 关闭 · j：企业网请用系统 Wi-Fi 菜单加入",
    "Cancel": "取消",
    "Confirm": "确认",

    # ---- tui.py ZH completeness (Phase 1B) ----
    "LAN view": "LAN 视图",
    "  Toggle with n (fourth in the cycle). ARP + ICMP sweep of the\n"
    "  local /24, enriched with: multi-tier OUI lookup (MA-L / MA-M /\n"
    "  MA-S, longest-prefix wins), reverse DNS, Bonjour cross-ref,\n"
    "  NBNS Status Query, SSDP M-SEARCH, UPnP friendlyName + modelName,\n"
    "  active mDNS browse, ICMP TTL fingerprint. Each row carries a\n"
    "  one-word class (phone / laptop / tv / camera / smart-home /\n"
    "  printer / nas / gaming / speaker / router); `[new]` chip flags\n"
    "  hosts first seen within the last 24 h.\n\n"
    "  Active discovery (NBNS / SSDP / mDNS-meta) is scene-gated:\n"
    "  home / office / audit default on, public defaults off. The\n"
    "  env var DITING_LAN_PROBE=0|1 overrides; DITING_LAN_UPNP_FETCH=0\n"
    "  keeps M-SEARCH on but skips the HTTP fetch of LOCATION XML.\n"
    "  On public Wi-Fi, uppercase P opens a consent modal — confirm\n"
    "  with y after a 2-second cooldown to run ONE active-probe sweep\n"
    "  and write a lan_active_probe_consented JSONL event.\n":
        "  按 n 切换（循环中的第四个视图）。对本机 /24 子网执行 ARP +\n"
        "  ICMP 扫描，并融合多级 OUI 查询（MA-L / MA-M / MA-S 最长前缀优先）、\n"
        "  反向 DNS、Bonjour 交叉关联、NBNS 状态查询、SSDP M-SEARCH、UPnP\n"
        "  friendlyName + modelName、主动 mDNS 浏览和 ICMP TTL 指纹。每行带\n"
        "  设备分类（phone / laptop / tv / camera / smart-home / printer /\n"
        "  nas / gaming / speaker / router）；`[new]` 标记 24 小时内首次发现\n"
        "  的主机。\n\n"
        "  主动探测（NBNS / SSDP / mDNS-meta）按场景门控：home / office /\n"
        "  audit 默认开启，public 默认关闭。可用 DITING_LAN_PROBE=0|1 覆盖；\n"
        "  DITING_LAN_UPNP_FETCH=0 保留 M-SEARCH 但跳过 LOCATION XML 拉取。\n"
        "  在公共 Wi-Fi 下按大写 P 打开确认弹窗 —— 等待 2 秒冷却后按 y 可\n"
        "  执行一次主动探测并写入 lan_active_probe_consented JSONL 事件。\n",
    "[INSIGHT]": "[洞察]",
    "[THREAT]": "[威胁]",
    "Signal history": "信号历史",
    "history": "历史",
    "Same physical AP": "同一物理 AP",
    "Roam history": "漫游历史",
    "Recommendation": "建议",
    "better candidate": "更优候选",
    "consider switching to {bssid} on {band}  ·  +{delta} dB":
        "建议切换到 {band} 上的 {bssid}  ·  +{delta} dB",
    "Other services on this host": "该主机上的其他服务",
    "Cross-surface": "跨视图关联",
    "c camera · r re-pair · u unpair · esc close":
        "c 摄像头 · r 重新配对 · u 解除配对 · esc 关闭",
    "Cannot join a hidden SSID": "无法加入隐藏 SSID",
    "[same-AP]": "[同 AP]",
    "[cross-AP]": "[跨 AP]",
    "local Mac (this host is you)": "本机 Mac（当前设备）",
    "also on BLE as {label}  ·  {rssi}": "同时在 BLE 中可见：{label}  ·  {rssi}",
    "likely the same device as BLE row {id}": "大概率与 BLE 行 {id} 为同一设备",
    "σ": "σ",

    # ---- Phase 4D: replay & troubleshoot CLI ----
    "replay: --speed requires a non-negative number": "replay：--speed 需要一个非负数",
    "replay: invalid --speed {val!r}": "replay：无效的 --speed 值 {val!r}",
    "replay: --type requires a comma-separated list": "replay：--type 需要逗号分隔的事件类型列表",
    "replay: --limit requires a positive integer": "replay：--limit 需要一个正整数",
    "replay: invalid --limit {val!r}": "replay：无效的 --limit 值 {val!r}",
    "replay: unknown option {opt!r}": "replay：未知选项 {opt!r}",
    "replay: no diting-*.jsonl found in current directory": "replay：当前目录未找到 diting-*.jsonl",
    "replay: file not found: {path}": "replay：未找到文件：{path}",
    "replay: no matching events to play.": "replay：没有匹配的事件可回放。",
    "troubleshoot: --log requires a file path": "troubleshoot：--log 需要一个文件路径",
    "troubleshoot: unknown option {opt!r}": "troubleshoot：未知选项 {opt!r}",
    "troubleshoot: unexpected argument {arg!r}": "troubleshoot：多余的参数 {arg!r}",
    "troubleshoot: unknown scenario {scenario!r} (expected zoom / slow / roam)":
        "troubleshoot：未知场景 {scenario!r}（仅支持 zoom / slow / roam）",
    "troubleshoot: log file not found: {path}": "troubleshoot：未找到日志文件：{path}",
    "Troubleshoot [{scenario}] ({source}) — Verdict: {verdict}":
        "场景诊断 [{scenario}]（{source}）— 结论：{verdict}",
    "Checks:": "检查项：",
    "Recommendations:": "建议：",
    "OK": "正常",
    "WARN": "警告",
    "CRITICAL": "严重",
    "Packet loss causes voice/video freezes: check gateway vs WAN target to isolate Wi-Fi vs ISP.":
        "丢包会导致音视频卡顿：对比网关与公网探测目标，区分 Wi-Fi 侧还是运营商侧问题。",
    "Frequent RTT spikes degrade real-time calls: move to 5/6 GHz or reduce background airtime load.":
        "频繁延迟尖峰会影响实时通话：切换至 5/6 GHz 或减少后台空口占用。",
    "Link drops will disconnect calls immediately: inspect AP signal edge and roam settings.":
        "链路断开会直接导致通话中断：检查 AP 信号边缘覆盖与漫游策略。",
    "Low SNR (< 20 dB): move closer to the AP or eliminate physical obstructions.":
        "信噪比偏低（< 20 dB）：靠近 AP 或减少物理遮挡。",
    "2.4 GHz is narrow and crowded: switch to a 5 GHz or 6 GHz SSID/band for higher throughput.":
        "2.4 GHz 频宽窄且拥挤：切换到 5 GHz 或 6 GHz 以获得更高吞吐。",
    "Weak signal forces lower MCS rates: reposition closer to the AP or add a mesh node.":
        "弱信号会迫使协商速率下降：靠近 AP 或增补 Mesh 节点。",
    "Heavy co-channel contention: move your AP to a cleaner channel (e.g. DFS or less-used 5 GHz channel).":
        "同频干扰严重：将 AP 调整到更干净的信道（例如 DFS 或空闲 5 GHz 信道）。",
    "TCP retransmissions from packet loss collapse throughput: resolve gateway/WAN loss first.":
        "丢包引发的 TCP 重传会显著拉低速率：请先排查网关/公网丢包。",
    "Repeated disassociations during handoff: enable 802.11k/v/r on your APs or check sticky-client thresholds.":
        "切换期间频繁断连：在 AP 启用 802.11k/v/r 或检查粘性终端踢除阈值。",
    "Excessive band-steering ping-pong: split 2.4/5 GHz SSIDs or relax AP band-steering aggressiveness.":
        "2.4/5 GHz 频段来回切换过于频繁：拆分双频 SSID 或调低 AP 频段引导激进程度。",
    "Frequent inter-AP ping-pong: lower overlapping AP TX power so cell boundaries are crisp.":
        "跨 AP 频繁乒乓漫游：适当降低重叠 AP 发射功率以清晰划分覆盖边界。",
    "Client held onto a weak AP (< -78 dBm): raise minimum basic rate or add coverage in this room.":
        "终端长期粘在弱信号 AP（< -78 dBm）：提高最低基本速率或在当前区域补盲。",
    "Capture a longer session with `diting stream --duration 5m --out cap.jsonl` and re-run troubleshoot.":
        "请先用 `diting stream --duration 5m --out cap.jsonl` 录制更长会话后再诊断。",
    "Connect to a Wi-Fi network first, or pass `--log <file.jsonl>` to diagnose offline.":
        "请先连接 Wi-Fi，或使用 `--log <file.jsonl>` 对离线日志执行诊断。",
    "Very weak RSSI: move closer to the AP or switch to a stronger nearby BSSID.":
        "RSSI 过弱：靠近 AP 或切换到附近信号更强的 BSSID。",
    "Low negotiated PHY rate: check channel width (40/80 MHz) and signal quality.":
        "协商物理速率偏低：检查频宽（40/80 MHz）与信号质量。",
    "Legacy PHY mode limits throughput; prefer an 802.11ac/ax/be AP when available.":
        "老旧 PHY 模式限制吞吐：优先连接 802.11ac/ax/be AP。",
    "Live radio link looks healthy; capture 5 min during an issue (`diting stream --duration 5m --out cap.jsonl`) and re-run with `--log cap.jsonl`.":
        "当前实时无线链路健康；可在问题复现时录制 5 分钟（`diting stream --duration 5m --out cap.jsonl`）再用 `--log cap.jsonl` 诊断。",
    # ---- Room privacy / hidden-camera checkup CLI ----
    "FINDINGS": "发现可疑项",
    "CLEAR": "未发现异常",
    "HIGH": "高",
    "MEDIUM": "中",
    "Room privacy checkup — Verdict: {verdict}":
        "房间防偷拍巡检 — 结论：{verdict}",
    "  LAN hosts scanned: {lan} · ONVIF responders: {onvif} · Wi-Fi APs scanned: {wifi}":
        "  已扫描局域网主机：{lan} · ONVIF 响应：{onvif} · 已扫描 Wi-Fi 热点：{wifi}",
    "  LAN hosts scanned: {lan} · ONVIF responders: {onvif} · Wi-Fi APs scanned: {wifi} · BLE devices: {ble}":
        "  已扫描局域网主机：{lan} · ONVIF 响应：{onvif} · 已扫描 Wi-Fi 热点：{wifi} · BLE 设备：{ble}",
    "LAN camera findings:": "局域网摄像头疑似项：",
    "Suspicious Wi-Fi APs:": "可疑 Wi-Fi 热点：",
    "Nearby BLE trackers & camera beacons:": "附近蓝牙追踪器与摄像头信标：",
    "Tracker": "追踪器",
    "BLE Camera": "蓝牙摄像头",
    "Router / gateway security ({ip}) — {status}:":
        "路由器 / 网关安全体检（{ip}）— {status}：",
    "  DNS latency: {ms} ms · NXDOMAIN hijack: {hijack}":
        "  DNS 延迟：{ms} ms · NXDOMAIN 劫持：{hijack}",
    "  No risky management ports, UPnP port mappings, NAT-PMP exposure, or DNS hijacking detected.":
        "  未发现高危管理端口、UPnP 端口映射、NAT-PMP 暴露或 DNS 劫持。",
    "<hidden SSID>": "<隐藏 SSID>",
    "  No networked cameras or suspicious spy-camera APs detected.":
        "  未检测到联网摄像头或可疑偷拍热点。",
    "Notes:": "提示：",
    "hidden SSID at very close range ({rssi} dBm >= {thresh} dBm)":
        "极近距离隐藏 SSID（{rssi} dBm >= {thresh} dBm）",
    "matches spy-camera AP pattern ({label})":
        "命中偷拍摄像头热点特征（{label}）",
    "LAN sweep timed out after {sec}s — re-run with a larger --duration":
        "局域网扫描在 {sec}s 后超时 — 请增大 --duration 后重试",
    "LAN sweep timed out after {sec}s (inspected {n} partial host(s))":
        "局域网扫描在 {sec}s 后超时（已检查部分主机 {n} 台）",
    "LAN unavailable: not associated to an IPv4 Wi-Fi network":
        "局域网不可用：当前未连接 IPv4 Wi-Fi 网络",
    "LAN unavailable: {reason}":
        "局域网不可用：{reason}",
    "Wi-Fi scan unavailable: diting-tianer helper not found":
        "Wi-Fi 扫描不可用：未找到 diting-tianer helper",
    "Wi-Fi scan unavailable: {reason}":
        "Wi-Fi 扫描不可用：{reason}",
    "ONVIF WS-Discovery ({detail})":
        "ONVIF 设备发现（{detail}）",
    "camera vendor OUI ({vendor})":
        "摄像头厂商 OUI（{vendor}）",
    "UPnP camera signature ({banner})":
        "UPnP 摄像头特征（{banner}）",
    "camera hostname/Bonjour clue ({label})":
        "摄像头主机名 / Bonjour 线索（{label}）",
    "Bonjour camera/stream service":
        "Bonjour 摄像头 / 视频流服务",
    "camera ports open: {ports}":
        "开放摄像头端口：{ports}",
    "RTSP OPTIONS confirmed ({banner})":
        "RTSP OPTIONS 协议确认（{banner}）",
    "HTTP camera banner ({banner})":
        "HTTP 摄像头特征页（{banner}）",
    "BLE tracker signature ({detail})":
        "蓝牙追踪器特征（{detail}）",
    "Apple Find My / AirTag offline beacon (0x004C type 0x12)":
        "Apple Find My / AirTag 离线追踪信标（0x004C 类型 0x12）",
    "Samsung SmartTag tracker service (FD5A)":
        "Samsung SmartTag 追踪器服务（FD5A）",
    "Tile tracker service (FEED)":
        "Tile 追踪器服务（FEED）",
    "Chipolo tracker service (FE33)":
        "Chipolo 追踪器服务（FE33）",
    "Google Find My Device service (FE2C)":
        "Google Find My Device 追踪器服务（FE2C）",
    "Google Find My Device tracker (FEAA)":
        "Google Find My Device 追踪器信标（FEAA）",
    "Apple Find My service (FD44)":
        "Apple Find My 追踪器服务（FD44）",
    "BLE name matches spy-camera pattern ({name})":
        "蓝牙名称命中偷拍摄像头特征（{name}）",
    "BLE scan unavailable: diting-tianer helper not found":
        "BLE 扫描不可用：未找到 diting-tianer helper",
    "BLE scan unavailable: Bluetooth permission denied":
        "BLE 扫描不可用：未授予蓝牙权限",
    "BLE scan unavailable: {reason}":
        "BLE 扫描不可用：{reason}",
    "Gateway audit unavailable: {reason}":
        "网关安全体检不可用：{reason}",
    "risky gateway ports open: {ports}":
        "网关开放高危端口：{ports}",
    "UPnP IGD has {n} active port-forwarding rule(s)":
        "UPnP IGD 存在 {n} 条生效的端口映射规则",
    "UPnP IGD enabled on router (0 active port mappings)":
        "路由器已开启 UPnP IGD（当前 0 条活跃端口映射）",
    "NAT-PMP enabled on gateway (UDP 5351)":
        "网关已开启 NAT-PMP（UDP 5351）",
    "DNS NXDOMAIN hijacking detected ({ips})":
        "检测到 DNS NXDOMAIN 劫持（{ips}）",
    "skipped (local Fake-IP VPN/proxy)":
        "已跳过（检测到本机 Fake-IP 代理/VPN）",
    "Location Services": "定位服务",
    "Bluetooth": "蓝牙",
    "Notifications": "通知",
    "Wi-Fi SSIDs redacted by macOS Location Services — run 'diting setup' to grant permission for spy-camera AP detection":
        "Wi-Fi SSID 被 macOS「定位服务」隐藏 — 请运行 `diting setup` 授权以启用偷拍热点检测",
    "Reminder: offline SD-card or cellular cameras do not appear on LAN/Wi-Fi scans; inspect mirrors, smoke detectors, adapters, and clocks visually or with diting-mobile's optical assistant.":
        "提示：纯离线插卡或 4G 流量偷拍摄像头不会出现在局域网或 Wi-Fi 扫描中；请同时配合目视检查或 diting-mobile 的光学红外/反光辅助排查镜面、烟感、充电头和闹钟等高危位置。",
    "checkup: invalid --duration {val!r}": "checkup：无效的 --duration 值 {val!r}",
    "checkup: --duration must be positive": "checkup：--duration 必须为正数",
    "checkup: unknown option {opt!r}": "checkup：未知选项 {opt!r}",
    "diting {cmd}: unknown option {opt!r}": "diting {cmd}：未知选项 {opt!r}",
    "diting {cmd}: {flag} requires a value": "diting {cmd}：{flag} 需要指定值",
    "capture {action}: unknown option {opt!r}": "capture {action}：未知选项 {opt!r}",
    "capture {action}: {flag} requires a value": "capture {action}：{flag} 需要指定值",
    "{n} host": "{n} 台主机",
    "Keyboard": "键盘",
    "Trackpad": "触控板",
    "Mouse": "鼠标",
    "Fitness Band": "手环",
    "Wearable": "穿戴设备",
    "Access Point": "无线 AP",
    "denied": "未授权",
    "not_determined": "等待中",
    "log": "离线日志",
    "live": "实时",
    "packet_loss": "丢包",
    "latency_jitter": "延迟抖动",
    "disassociations": "断连",
    "snr": "信噪比",
    "rssi": "信号强度",
    "co_channel_crowding": "同信道拥挤",
    "band_ping_pong": "频段乒乓切换",
    "inter_ap_roams": "跨 AP 漫游",
    "roam_rate": "漫游频率",
    "sticky_rssi_floor": "粘连弱信号下限",
    "network_changes": "网络切换",
    "tx_rate": "协商速率",
    "phy_mode": "PHY 模式",
    "association": "Wi-Fi 关联",
    "telemetry": "遥测数据",
    "insufficient telemetry in log for this scenario": "日志中缺少该场景所需的足够遥测数据",
    "not associated to any Wi-Fi network": "当前未连接任何 Wi-Fi 网络",
    "{n} loss bursts (peak {pct}%)": "{n} 次丢包突发（峰值 {pct}%）",
    "{n} loss bursts": "{n} 次丢包突发",
    "{n} latency spikes (max {rtt} ms)": "{n} 次延迟尖峰（最高 {rtt} ms）",
    "{n} latency spikes": "{n} 次延迟尖峰",
    "{n} disassociations": "{n} 次断连",
    "median SNR {snr} dB (< 20 dB)": "SNR 中位数 {snr} dB（< 20 dB）",
    "median SNR {snr} dB": "SNR 中位数 {snr} dB",
    "connected on {band}": "当前频段 {band}",
    "median RSSI {rssi} dBm": "RSSI 中位数 {rssi} dBm",
    "{n} co-channel APs on ch {ch}": "信道 {ch} 有 {n} 个同信道 AP",
    "{n} co-channel APs": "{n} 个同信道 AP",
    "{bs}/{total} roams were 2.4/5 GHz band switches": "{bs}/{total} 次漫游为 2.4/5 GHz 频段切换",
    "{n} inter-AP roams": "{n} 次跨 AP 漫游",
    "{n} roams observed": "观测到 {n} 次漫游",
    "minimum RSSI dropped to {rssi} dBm": "最低 RSSI 曾跌至 {rssi} dBm",
    "RSSI {rssi} dBm (< -75 dBm)": "RSSI {rssi} dBm（< -75 dBm）",
    "SNR {snr} dB (< 18 dB)": "SNR {snr} dB（< 18 dB）",
    "2.4 GHz band": "2.4 GHz 频段",
    "Tx Rate {rate} Mbps (< 100)": "协商速率 {rate} Mbps（< 100）",
    "Tx Rate {rate} Mbps": "协商速率 {rate} Mbps",
    "legacy PHY {phy}": "老旧 PHY {phy}",
    "Aruba AP beacon": "Aruba AP 信标",
    "Aruba beacon": "Aruba 信标",
    "Garmin wearable": "佳明穿戴设备",
    "Sony audio": "索尼音频",
    "Marshall audio": "马歇尔音频",
    "OPPO Nearby": "OPPO 附近设备",
    "Huawei Nearby": "华为附近设备",
    "Xiaomi HyperOS": "小米澎湃互联",
    "Amazfit / Zepp": "华米穿戴",
    "Bose audio": "Bose 音频",
    "Sennheiser audio": "森海塞尔音频",
    "Google Fast Pair": "Google 快速配对",
    "Matter device": "Matter 智能设备",
    "BTHome sensor": "BTHome 传感器",
    "SwitchBot": "SwitchBot 设备",
    "Qingping sensor": "青萍传感器",
    "Swift Pair": "Windows 快速配对",
    "Samsung Continuity": "三星互联",
    "Eddystone": "Eddystone 信标",
    "Eddystone-UID": "Eddystone-UID 信标",
    "Eddystone-URL": "Eddystone-URL 信标",
    "Eddystone-TLM": "Eddystone-TLM 遥测",
    "Eddystone-EID": "Eddystone-EID 加密信标",
    "Samsung SmartTag": "三星 SmartTag",
    "Tile tracker": "Tile 追踪器",
    "Chipolo tracker": "Chipolo 追踪器",
    "Apple Find My tracker": "Apple 查找追踪器",
    "Google Find My Device tracker": "Google 查找追踪器",
    "Apple Find My / AirTag": "Apple 查找 / AirTag",
    "diting calibrate: --duration expects an integer (got {raw!r})": "diting calibrate: --duration 需要整数（收到 {raw!r}）",
    "diting calibrate: --duration must be a positive integer (got {raw!r})": "diting calibrate: --duration 需要正整数（收到 {raw!r}）",
    "Computer": "电脑",
    "Gaming": "游戏机",
    "Peripheral": "外设",
    "Smart Home": "智能家居",
    "Sensor": "传感器",
    "Phone": "手机",
    "Tablet": "平板",
    "IoT": "物联网设备",
    "Windows Desktop": "Windows 台式机",
    "Windows Laptop": "Windows 笔记本",
    "Surface Hub": "Surface Hub",
    "Windows Phone": "Windows 手机",
    "Windows IoT": "Windows 物联网",
    "Google Find My tracker": "Google 查找追踪器",
    "Honor Nearby": "荣耀附近设备",
    "JBL audio": "JBL 音频",
    "Jabra audio": "捷波朗音频",
    "Fitbit wearable": "Fitbit 穿戴设备",
    "Aqara smart home": "绿米 Aqara 智能家居",
    "Tuya smart home": "涂鸦智能家居",
    "Google Nearby": "Google 附近设备",
    "Refreshing BLE list…": "正在刷新蓝牙列表…",
    "seen": "最近活跃",
    "BLE sort: {mode}": "蓝牙排序：{mode}",
    "Already connected to this access point": "已连接到该接入点",
    "RSSI {rssi} dBm": "信号强度 {rssi} dBm",
    "SNR {snr} dB": "信噪比 {snr} dB",
    "ONVIF WS-Discovery (NetworkVideoTransmitter)": "ONVIF WS-Discovery 发现（网络视频发射器）",
    "Tile tracker service (FEEC)": "Tile 追踪器服务（FEEC）",
    "Chipolo tracker service (FE65)": "Chipolo 追踪器服务（FE65）",
    "Unknown tracker": "未知追踪器",
    "latency monitor disabled in log — cannot rule out packet loss": "日志未开启延迟监测 — 无法排除丢包",
    "log spans {n} network switches — metrics mix multiple networks": "日志跨越 {n} 次网络切换 — 指标混合了多个网络",
    "Enable latency monitoring (`diting stream`) and re-run troubleshoot for accurate call-quality checks.": "请开启延迟监测（`diting stream`）后重新运行 troubleshoot 以准确评估通话质量。",
    "restricted": "受限",
    "BLE scan unavailable: helper missing ble-scan — rebuild or reinstall diting":
        "BLE 扫描不可用：helper 缺少 ble-scan — 请重新构建或重装 diting",
    "BLE scan unavailable: helper unavailable — run 'diting setup' or reinstall diting":
        "BLE 扫描不可用：helper 不可用 — 请运行 `diting setup` 或重装 diting",
    "BLE scan unavailable: Bluetooth powered off or helper exited with error":
        "BLE 扫描不可用：蓝牙可能已关闭，或 helper 异常退出",
    "not associated; cannot enumerate the LAN":
        "当前未连接 Wi-Fi，无法枚举局域网设备",
    "BLE unavailable (helper incompatible: missing ble-scan) — rebuild with `make helper` or reinstall diting":
        "BLE 不可用（helper 不兼容：缺少 ble-scan）— 请执行 `make helper` 重新构建或重装 diting",
    "BLE scan failed (Bluetooth may be powered off or helper exited with error)":
        "BLE 扫描失败（蓝牙可能已关闭，或 helper 异常退出）",
    "Ping": "Ping 探测",
    "Ports": "端口扫描",
    "WoL": "网络唤醒",
    "Trust": "信任状态",
    "Alias": "别名",
    "Actions": "交互操作",
    "confirmed": "已确认",
    "unconfirmed": "未确认",
    "suspicious": "可疑",
    "↑/↓ prev/next · p ping · s ports · w WoL · t trust · Esc / i to close":
        "↑/↓ 切换 · p Ping · s 扫描端口 · w 唤醒 · t 信任状态 · Esc / i 关闭",
    "Trust state unavailable for this host": "该主机暂不支持设置信任状态",
    "Trust state updated: {state}": "信任状态已更新：{state}",
    "Wake-on-LAN requires a non-randomised unicast MAC": "网络唤醒需要非随机单播 MAC 地址",
    "Wake-on-LAN failed: {err}": "网络唤醒失败：{err}",
    "Wake-on-LAN magic packet sent to {mac}": "已向 {mac} 发送网络唤醒魔术包",
    "Pinging {ip}…": "正在 Ping {ip}…",
    "Ping failed: {err}": "Ping 失败：{err}",
    "Ping {ip}: {ok}/{total} replied · avg {avg:.1f} ms": "Ping {ip}：{ok}/{total} 响应 · 平均 {avg:.1f} ms",
    "Ping {ip}: 0/{total} replied (unreachable)": "Ping {ip}：0/{total} 响应（不可达）",
    "Scanning common ports on {ip}…": "正在扫描 {ip} 的常见端口…",
    "Port scan refused: {err}": "端口扫描被拒绝：{err}",
    "Open ports on {ip}: {ports}": "{ip} 开放端口：{ports}",
    "No common ports open on {ip}": "{ip} 未发现常见开放端口",
    "diting outages: --days requires a positive number": "diting outages：--days 需要一个正数",
    "diting outages: --days must be > 0, got {val!r}": "diting outages：--days 必须大于 0，收到 {val!r}",
    "Outages (last {days:g}d): {n} · downtime {down:.1f}s · uptime {up:.2f}%":
        "断网记录（最近 {days:g} 天）：{n} 次 · 累计中断 {down:.1f}s · 可用率 {up:.2f}%",
    "(no outages recorded)": "（暂无断网记录）",
    # Stage 3A — `diting daemon` & TUI coexistence
    "daemon: active": "守护进程：运行中",
    "manage the 24x7 background sentinel (status / start / stop / restart / install / uninstall / logs / run)":
        "管理 7x24 后台哨兵守护进程（status / start / stop / restart / install / uninstall / logs / run）",
    "logs: number of trailing log lines": "logs：输出的末尾日志行数",
    "run: optional bounded duration in seconds (e.g. 10s)": "run：可选运行时长（如 10s）",
    "emit structured JSON output": "输出结构化 JSON",
    "diting daemon: -n requires a positive integer": "diting daemon：-n 需要正整数",
    "diting daemon: --duration requires a value (e.g. 10s)":
        "diting daemon：--duration 需要参数值（例如 10s）",
    "diting daemon: invalid --duration {val!r}": "diting daemon：无效的 --duration {val!r}",
    "diting {cmd}: unknown action or option {opt!r}":
        "diting {cmd}：未知子操作或选项 {opt!r}",
    "running": "运行中",
    "stopped": "未运行",
    "installed": "已安装",
    "not installed": "未安装",
    "Installed launchd agent at {path}": "已安装 launchd 守护项：{path}",
    "Uninstalled launchd agent ({path})": "已卸载 launchd 守护项（{path}）",
    "diting daemon is already running (pid {pid}).":
        "diting 守护进程已在运行中（pid {pid}）。",
    "Started diting daemon (pid {pid}).": "已启动 diting 守护进程（pid {pid}）。",
    "diting daemon failed to start; check `diting daemon logs`.":
        "diting 守护进程启动失败；请通过 `diting daemon logs` 查看日志。",
    "diting daemon is not running.": "diting 守护进程当前未运行。",
    "Stopped diting daemon.": "已停止 diting 守护进程。",
    "Restarted diting daemon (pid {pid}).": "已重启 diting 守护进程（pid {pid}）。",
    "diting daemon failed to restart.": "diting 守护进程重启失败。",
    "diting daemon failed to stop (pid {pid}).": "diting 守护进程停止失败（pid {pid}）。",
    "diting daemon is already running.": "diting 守护进程已在运行中。",
    "Failed to load launchd agent at {path}: {detail}": "加载 launchd 守护项失败（{path}）：{detail}",
    "(SSID hidden)": "（名称受定位权限保护）",
    "error": "错误",
    "unsupported": "不支持",
    "wan": "外网",
    "loss_burst": "连续丢包",
    "target outside active private LAN": "目标不在当前活跃私有局域网内",
    "Helper not found — install diting.app first.": "未找到辅助应用 — 请先安装 diting.app。",
    "diting outages: --days must be a finite number in (0, 36500], got {val!r}":
        "diting outages：--days 必须为 (0, 36500] 范围内的有限数字，收到 {val!r}",
    # Stage v3.1 — 7x24 weekly report & JSON pairing
    "diting report: --json and --markdown cannot be combined":
        "diting report：--json 与 --markdown 不能同时使用",
    "diting report: --days requires a positive number":
        "diting report：--days 需要一个正数",
    "diting report: --days must be a finite number in (0, 36500], got {val!r}":
        "diting report：--days 必须为 (0, 36500] 范围内的有限数字，收到 {val!r}",
    "diting {days:g}d network report — score {score}/100 [{grade}] · uptime {up:.2f}%":
        "diting 最近 {days:g} 天网络周报 — 稳定性评分 {score}/100 [{grade}] · 可用率 {up:.2f}%",
    "stability trend: {spark} · outages {n} ({down:.1f}s) · spikes {spikes} · roams {roams}":
        "稳定性趋势：{spark} · 断网 {n} 次（{down:.1f}s）· 延迟尖峰 {spikes} 次 · 漫游 {roams} 次",
    "fault attribution: ISP/WAN {wan_n} ({wan_s:.1f}s) · router {rtr_n} ({rtr_s:.1f}s) · Wi-Fi {wifi_n} ({wifi_s:.1f}s)":
        "故障归因：外网/运营商 {wan_n} 次（{wan_s:.1f}s）· 路由器网关 {rtr_n} 次（{rtr_s:.1f}s）· 本机 Wi-Fi {wifi_n} 次（{wifi_s:.1f}s）",
    "peak jitter window: {window} (local time)":
        "高频抖动时段：{window}（本地时间）",
    "peak jitter window: (no recurring jitter window)":
        "高频抖动时段：（未发现周期性抖动时段）",
    "(no recurring jitter window)": "（未发现周期性抖动时段）",
    "devices ({days:g}d): {new_lan} new LAN · {unconf} unconfirmed LAN · {new_ble} new BLE":
        "设备动态（{days:g} 天）：新增局域网 {new_lan} 台 · 未确认局域网 {unconf} 台 · 新增蓝牙 {new_ble} 个",
    "unconfirmed lingering devices:": "驻留的未确认设备：",
    "[{kind}] {label}{vendor} — {days_seen}d seen · avg dwell {dwell} · {state}":
        "[{kind}] {label}{vendor} — 出现 {days_seen} 天 · 平均驻留 {dwell} · {state}",
    "(no unconfirmed lingering devices)": "（暂无驻留的未确认设备）",
    "diting {days:g}d Network & Device Report": "diting 最近 {days:g} 天网络与设备洞察周报",
    "Stability Score": "稳定性评分",
    "Uptime": "网络可用率",
    "outages": "次断网",
    "Fault Attribution": "中断归因",
    "Peak Jitter Window": "高频抖动时段",
    "Device Activity": "设备动态",
    "new LAN": "台新增局域网",
    "unconfirmed LAN": "台未确认局域网",
    "new BLE": "个新增蓝牙",
    "Unconfirmed Lingering Devices": "驻留未确认设备排行",
    "Weekly Report": "网络周报",
    "w / Esc / q to close": "w / Esc / q 关闭",
    "Run `brew upgrade --cask diting` to install it.":
        "运行 `brew upgrade --cask diting` 进行升级。",
    "updating diting via Homebrew (`brew upgrade --cask diting`) …":
        "正在通过 Homebrew（`brew upgrade --cask diting`）升级 diting …",
    # Round 1 convergence — `diting.app` guidance copy sweep & TUI/CLI polish
    "WARNING: SSID and BSSID are hidden. CoreWLAN is redacted by Location\n"
    "         Services and neither diting.app nor SCDynamicStore returned\n"
    "         them. Run `diting setup` to grant Location Services to\n"
    "         diting.app, or see README's macOS 26 caveats section.\n":
        "警告：SSID 与 BSSID 不可见。CoreWLAN 被「定位服务」隐藏，\n"
        "      diting.app 与 SCDynamicStore 均未返回该信息。请运行\n"
        "      `diting setup` 为 diting.app 授予「定位服务」权限，\n"
        "      或参考 README 的「macOS 26 注意事项」一节。\n",
    "note: diting.app not found and could not be built.\n"
    "      Scan list will be TCC-redacted. To fix, install the\n"
    "      Swift toolchain (Xcode CLT) and rerun, or build helper/\n"
    "      manually. See README's helper section.":
        "提示：未找到 diting.app，且自动构建失败。\n"
        "      扫描列表将被 TCC 隐藏。请安装 Swift 工具链（Xcode CLT）\n"
        "      后重试，或手动构建 helper/ 目录。详见 README 的\n"
        "      「Helper」一节。",
    "  macOS 14.4+ redacts SSID / BSSID in scan results unless the\n"
    "  caller has Location Services granted; CoreBluetooth refuses\n"
    "  to enter poweredOn for processes without Bluetooth grant. A\n"
    "  Terminal-launched Python CLI cannot earn either. The helper\n"
    "  is a tiny Swift .app bundle that can — diting auto-builds\n"
    "  it on first launch, opens it once so macOS shows the prompts,\n"
    "  and from then on shells out to the bundle for unredacted\n"
    "  scan data plus the BLE feed.\n\n"
    "  Build / grant: ./helper/build.sh, then\n"
    "    open helper/diting.app  (one-time, click Allow).\n"
    "  Leave the bundle in place; do NOT move it to /Applications/\n"
    "  (TCC keys grants by cdhash so a copy forces a re-grant).\n":
        "  macOS 14.4+ 扫描结果里的 SSID / BSSID 会被遮蔽，除非调用者\n"
        "  已获得「定位服务」授权；没有「蓝牙」授权的进程，CoreBluetooth\n"
        "  也不会进入 poweredOn。从终端启动的 Python CLI 拿不到任何一项。\n"
        "  辅助进程是一个小巧的 Swift .app 包 —— 它能 —— diting 首\n"
        "  次启动时自动编译并 open 一次，让 macOS 弹出授权提示，之后所有\n"
        "  扫描和 BLE 数据都通过它拿到完整结果。\n\n"
        "  构建 / 授权：./helper/build.sh，然后\n"
        "    open helper/diting.app  （一次性，点 Allow 即可）。\n"
        "  让包留在原地；不要移动到 /Applications/\n"
        "  （TCC 按 cdhash 记授权，复制 / 移动会强制让你重新授权）。\n",
    "Enable diting there, then re-run `diting setup`.":
        "在那里启用 diting，然后重新运行 `diting setup`。",
    "Wi-Fi scan unavailable: diting.app helper not found":
        "Wi-Fi 扫描不可用：未找到 diting.app 辅助应用",
    "BLE scan unavailable: diting.app helper not found":
        "BLE 扫描不可用：未找到 diting.app 辅助应用",
    "BLE scan unavailable: Bluetooth permission {state} — run 'diting setup' to grant Bluetooth access to diting.app":
        "BLE 扫描不可用：蓝牙权限为「{state}」— 请运行 `diting setup` 为 diting.app 授予蓝牙权限",
    "diting.app helper not found; cannot scan Wi-Fi":
        "未找到 diting.app 辅助应用，无法扫描 Wi-Fi",
    "diting.app helper not found; cannot scan BLE":
        "未找到 diting.app 辅助应用，无法扫描 BLE",
    "BLE unavailable (permission: denied) — run `diting setup` or grant Bluetooth access to diting.app in System Settings → Privacy & Security → Bluetooth":
        "BLE 不可用（蓝牙权限：未授权）— 请运行 `diting setup`，或在「系统设置 → 隐私与安全性 → 蓝牙」中为 diting.app 授权",
    "BLE unavailable (permission: unavailable) — reinstall diting.app or run `diting setup`":
        "BLE 不可用（权限不可用）— 请重新安装 diting.app 或运行 `diting setup`",
    "BLE unavailable (Bluetooth permission: {state}) — run `diting setup` to grant Bluetooth access to diting.app":
        "BLE 不可用（蓝牙权限：{state}）— 请运行 `diting setup` 为 diting.app 授予蓝牙权限",
    "Forwarding runs while `diting daemon`, `diting`, or `diting stream` is active.":
        "当 `diting daemon`、`diting` 或 `diting stream` 运行时会自动转发事件。",
    "open 7-day network health, outage attribution & newcomer report":
        "打开最近 7 天网络稳定性、断网归因与新设备报告",
    "manage the 24x7 background launchd sentinel":
        "管理 7x24 后台 launchd 常驻守护进程",
    "7-day network stability, fault attribution & newcomer report":
        "最近 7 天网络稳定性评分、断网归因与陌生设备报告",
    "list recorded connectivity outages and merged uptime":
        "查看历史断网时间线与合并可用率",
    "(loading 7-day network report)":
        "（正在加载最近 7 天网络报告）",
    "Private Wi-Fi Device":
        "随机 MAC 设备",
    "browse unified historical outages, network, device & security events":
        "浏览历史断网、网络波动、设备上下线与安全告警时间线",
    "review online/7d devices & confirm or flag trust state":
        "核查当前在线与最近 7 天设备，确认已知设备或标记可疑设备",
    "mobile peer: {summary} (last active {ts})":
        "已连接手机：{summary}（最近活跃 {ts}）",
    "mobile peer: (awaiting phone QR scan / first sync)":
        "已连接手机：（等待手机扫码或首次同步）",
    "(current network)":
        "（当前网络）",
    "(hidden SSID)":
        "（隐藏 SSID）",
    "(new network)":
        "（新网络）",
    "(no historical events in window)":
        "（所选时间范围内无历史事件）",
    "no historical events in window":
        "所选时间范围内无历史事件",
    "(no matching devices)":
        "（没有匹配的设备）",
    "Activity history (last {win}, filter={cat}): {shown}/{total} event(s) — outages {outages} · network {net} · devices {dev} · security {sec}":
        "历史活动记录（最近 {win}，筛选={cat}）：显示 {shown}/{total} 条 — 断网 {outages} · 网络 {net} · 设备 {dev} · 安全 {sec}",
    "Check AP signal strength, channel congestion, or run `diting troubleshoot roam`.":
        "请检查 AP 信号强度、信道拥挤度，或运行 `diting troubleshoot roam` 诊断漫游。",
    "Check optical modem/ONT link or ISP upstream health; local Wi-Fi stayed up.":
        "本地 Wi-Fi 保持连通，请检查光猫链路或运营商上游网络状态。",
    "Confirm if this belongs to your household/office, or Flag to track it as suspicious.":
        "若属于自有设备请点击「确认已知」，否则可「标记可疑」持续追踪。",
    "Confirmed {n} active online LAN device(s).":
        "已将当前在线的 {n} 台局域网设备确认为已知设备。",
    "Device {key} marked as {state}.":
        "设备 {key} 已标记为「{state}」。",
    "Devices":
        "设备",
    "Outages":
        "断网",
    "Next step":
        "处置建议",
    "network":
        "网络",
    "devices":
        "设备",
    "Devices (last {days:g}d): {online} online LAN · {unconf} unconfirmed · {susp} suspicious":
        "设备列表（最近 {days:g} 天）：当前在线局域网 {online} 台 · 未确认 {unconf} 台 · 可疑 {susp} 台",
    "Flagged suspicious — block this MAC in your router admin if unrecognized.":
        "已标记可疑 — 若非本人设备，请前往路由器管理后台拉黑此 MAC。",
    "Flagged suspicious — block {mac} in your router admin or run `diting checkup`.":
        "已标记可疑 — 请前往路由器管理后台拉黑 {mac}，或运行 `diting checkup` 深入排查。",
    "Gateway {old} -> {new}":
        "网关 {old} -> {new}",
    "ISP / WAN outage ({dur:.1f}s)":
        "运营商外网中断 ({dur:.1f}s)",
    "Inspect router load/power or LAN DHCP stability if gateway drops repeat.":
        "若网关失联反复出现，请检查路由器负载、供电或局域网 DHCP 稳定性。",
    "Interface disassociated":
        "无线网卡已断开关联",
    "LAN device IP changed: {name}":
        "局域网设备 IP 变更：{name}",
    "LAN device online: {name}":
        "局域网设备上线：{name}",
    "LAN device went offline: {name}":
        "局域网设备离线：{name}",
    "Left {ssid}":
        "已离开 {ssid}",
    "Link associated":
        "无线链路已关联",
    "Local router gateway unresponsive · peak loss {loss:.0f}%{ctx}":
        "本地路由器网关无响应 · 峰值丢包 {loss:.0f}%{ctx}",
    "Network switched to {target}":
        "网络已切换至 {target}",
    "New BLE device nearby: {name}":
        "发现附近新蓝牙设备：{name}",
    "New LAN device joined: {name}":
        "新局域网设备接入：{name}",
    "One-shot active LAN discovery run on {ssid}":
        "已在 {ssid} 执行单次局域网主动发现扫描",
    "Open Device Review to confirm known devices or flag unknown hardware.":
        "请打开「设备核查」确认自家已知设备，或标记陌生硬件。",
    "Private randomized Wi-Fi MAC — match the IP in your phone/tablet Wi-Fi settings, then Confirm if yours.":
        "私有随机 Wi-Fi MAC — 可在手机/平板 Wi-Fi 详情中核对 IP 地址，确认属于本人后点「确认已知」。",
    "RF motion disturbance near {loc}":
        "{loc} 附近检测到射频环境扰动",
    "Recurring nearby BLE peripheral — Confirm if owned by you, or Flag if unexpected.":
        "附近多次出现的蓝牙外设 — 若归属本人请点「确认已知」，若异常可点「标记可疑」。",
    "Review and confirm or flag this device in Devices.":
        "建议在设备核查列表中确认该设备是否已知，或标记可疑。",
    "Router gateway outage ({dur:.1f}s)":
        "路由器网关中断 ({dur:.1f}s)",
    "Router reachable, upstream internet timed out · peak loss {loss:.0f}%{ctx}":
        "路由器可达，上游互联网连接超时 · 峰值丢包 {loss:.0f}%{ctx}",
    "Run Security Checkup immediately and verify nearby wireless hardware.":
        "请立即运行「安全体检」并核查周边可疑无线设备。",
    "Run `diting troubleshoot zoom` if calls or streams are stuttering.":
        "若音视频会议或直播卡顿，可运行 `diting troubleshoot zoom` 诊断。",
    "Transient packet loss did not become a full outage; watch for recurrence.":
        "短暂丢包未演变为完全断网，建议观察是否周期性复发。",
    "Unrecognized LAN peer — inspect its IP/MAC on your router DHCP list, then Confirm or Flag.":
        "未识别局域网终端 — 请在路由器 DHCP 列表中核对其 IP/MAC，随后确认已知或标记可疑。",
    "User-consented active NBNS/SSDP/mDNS sweep":
        "用户授权的单次 NBNS/SSDP/mDNS 主动探测",
    "Wi-Fi connected to {ssid}":
        "Wi-Fi 已连接至 {ssid}",
    "Wi-Fi disassociated from access point{ctx}":
        "Wi-Fi 已与接入点断开关联{ctx}",
    "Wi-Fi disconnected":
        "Wi-Fi 已断开",
    "Wi-Fi link drop ({dur:.1f}s)":
        "Wi-Fi 链路掉线 ({dur:.1f}s)",
    "Wi-Fi roamed to AP {bssid}":
        "Wi-Fi 漫游至接入点 {bssid}",
    "could not uniquely resolve IP {ip} to a known LAN MAC":
        "无法将 IP {ip} 唯一解析到已知局域网 MAC 地址",
    "device identifier must not be empty":
        "设备标识不能为空",
    "diting Activity & Outage History ({win})":
        "diting 历史活动与断网记录（{win}）",
    "diting devices {action}: device identifier required":
        "diting devices {action}：缺少设备标识参数",
    "diting devices: --alias requires a value":
        "diting devices：--alias 需要提供备注名称",
    "diting devices: --days must be in (0, 36500], got {val!r}":
        "diting devices：--days 必须在 (0, 36500] 区间内，收到 {val!r}",
    "diting devices: --days requires a positive number":
        "diting devices：--days 需要提供正数天数",
    "diting devices: unknown action {act!r} (expected list, trust, flag, reset, or trust-active)":
        "diting devices：未知动作 {act!r}（可选：list、trust、flag、reset 或 trust-active）",
    "diting history: --category must be one of {choices}":
        "diting history：--category 必须属于 {choices}",
    "diting history: --limit must be in 1..500, got {val!r}":
        "diting history：--limit 必须在 1..500 之间，收到 {val!r}",
    "diting history: --limit requires a positive integer":
        "diting history：--limit 需要提供正整数",
    "diting history: --search requires a query string":
        "diting history：--search 需要提供搜索关键词",
    "diting history: --since requires a duration (e.g. 24h, 7d, 30d)":
        "diting history：--since 需要提供时长（例如 24h、7d、30d）",
    "diting history: invalid --since {val!r} (expected e.g. 24h, 7d, 30d)":
        "diting history：无效的 --since {val!r}（示例：24h、7d、30d）",
    "high confidence":
        "高置信度",
    "invalid LAN device key {val!r}":
        "无效的局域网设备键 {val!r}",
    "unrecognized device identifier {val!r} (pass a MAC address, active IP, or lan:/ble: key)":
        "无法识别设备标识 {val!r}（请传入 MAC 地址、当前在线 IP 或 lan:/ble: 完整键）",
    "{target} latency spike ({rtt:.0f} ms)":
        "{target} 延迟尖峰 ({rtt:.0f} ms)",
    "{target} packet loss burst ({loss:.0f}%)":
        "{target} 突发丢包 ({loss:.0f}%)",
    "All activity (includes jitter, link & RF motion)":
        "全部动态（含延迟波动、漫游与信号走动扰动）",
    "Any device on your Wi-Fi can request inbound internet port forwards via UDP 5351.":
        "同 Wi-Fi 下任意设备均可通过 UDP 5351 自动向路由器申请外网端口映射。",
    "Apps or devices on your Wi-Fi automatically opened external ports without asking you.":
        "局域网内的软件或设备在未提示你的情况下自动在路由器上开启了外网端口映射。",
    "Categories":
        "通知类别",
    "Check router placement or ISP modem link if drops continue.":
        "若持续出现掉线，请检查路由器摆放位置或光猫宽带线路。",
    "Check signal strength or reconnect closer to your Wi-Fi router if drops repeat.":
        "若反复掉线，请检查当前位置信号强度或靠近路由器重新连接。",
    "Cooldown":
        "同类合并间隔",
    "Latency spike on {target}: {rtt} ms":
        "{target} 延迟偏高：{rtt} ms",
    "If video calls stutter, pause large downloads or enable router QoS.":
        "若视频会议卡顿，建议暂停大文件下载或在路由器后台开启智能流控（QoS）。",
    "Important only (threats, home strangers, sustained drops)":
        "仅重要提醒（安全威胁、家里新陌生设备、持续断网）",
    "Mac banners":
        "Mac 桌面弹窗",
    "Marked suspicious — block this device in your router settings if unfamiliar.":
        "已标记可疑：若确认非本人设备，请在路由器后台拉黑该设备。",
    "Marked suspicious — block {mac} in your router settings or change your Wi-Fi password if unfamiliar.":
        "已标记可疑：若确认非本人设备，请在路由器后台拉黑 {mac} 或修改 Wi-Fi 密码。",
    "Mistyped domains are redirected instead of failing cleanly, which can intercept browsing or inject ads.":
        "不存在的域名被强行跳转到指定地址而非正常报错，可能存在运营商劫持或广告注入。",
    "Mobile push":
        "手机远程推送",
    "Multiple unfamiliar devices appeared on this network together":
        "当前网络短时间内同时出现多台未识别新设备",
    "NAT-PMP automatic port forwarding is enabled":
        "路由器开启了 NAT-PMP 自动端口映射",
    "Network quality observation from recent link probes":
        "基于近期链路探测生成的网络质量诊断",
    "New device joined your home Wi-Fi: {name}":
        "新设备接入家里 Wi-Fi：{name}",
    "Notification mode":
        "通知模式",
    "Off (silent timeline only)":
        "已关闭（仅静默记录历史，不弹通知）",
    "Open Device Review to mark your own devices or inspect unknown hosts.":
        "打开「设备核验」将自家设备标记为熟识，或排查未知设备。",
    "Open router settings ({gw}) -> Port Forwarding / UPnP -> turn off NAT-PMP if unused.":
        "打开路由器后台（{gw}）-> 端口转发 / UPnP -> 若无需使用请关闭 NAT-PMP。",
    "Open router settings ({gw}) -> System / Local Management -> disable Telnet, FTP, or remote debug ports.":
        "打开路由器后台（{gw}）-> 系统管理 / 本地管理 -> 关闭 Telnet、FTP 等明文调试端口。",
    "Loss burst on {target}: {loss}%":
        "{target} 发生丢包：{loss}%",
    "Paired mobile remote-camera preview audit":
        "已配对手机发起的远程摄像头预览审计记录",
    "Paused until":
        "已暂停通知至",
    "Quiet hours":
        "免打扰时段",
    "Review mapped devices below; disable UPnP in router settings ({gw}) unless online gaming or P2P requires it.":
        "请核对下方映射的内网设备；若无联机游戏或 P2P 需求，建议在路由器后台（{gw}）关闭 UPnP。",
    "Router UPnP exposed {count} internal port(s) to the internet":
        "路由器 UPnP 向公网开放了 {count} 个内网端口",
    "Router legacy management port open: {ports}":
        "路由器开放了不安全的旧版管理端口：{ports}",
    "Router or ISP is redirecting unknown domain lookups ({ips})":
        "路由器或宽带运营商劫持了未知域名解析（{ips}）",
    "Run Privacy Checkup and verify your Wi-Fi or nearby Bluetooth devices.":
        "建议运行「隐私体检」，核实当前连接的 Wi-Fi 热点或随行蓝牙设备。",
    "Security threats only":
        "仅高危安全告警",
    "Set Wi-Fi or router DNS to a trusted resolver such as 223.5.5.5, 1.1.1.1, or 8.8.8.8 (unless on a hotel login page).":
        "若非酒店/机场认证页，建议将 Wi-Fi 或路由器 DNS 改为 223.5.5.5、1.1.1.1 或 8.8.8.8。",
    "Unencrypted or debug services (such as Telnet/FTP) let devices on your Wi-Fi read or guess the router password.":
        "Telnet、FTP 等未加密服务会让同一 Wi-Fi 下的设备有机会截获或猜解路由器后台密码。",
    "Wireless security warning — review nearby networks or trackers":
        "无线安全风险提醒，请留意周边热点或随行追踪器",
    "RF stir at {loc} — σ {mag} dB":
        "{loc} 附近无线信号明显波动（{mag} dB）",
    "diting notify category: expected <{cats}> <on|off>":
        "diting notify category：需要传入 <{cats}> <on|off>",
    "diting notify cooldown: duration must be between 60s and 24h":
        "diting notify cooldown：合并间隔需在 60s 到 24h 之间",
    "diting notify cooldown: expected duration (e.g. 5m, 15m, 1h)":
        "diting notify cooldown：需要提供时长（例如 5m、15m、1h）",
    "diting notify mode: expected one of {modes}":
        "diting notify mode：模式必须属于 {modes}",
    "diting notify quiet-hours: expected off or HH:MM-HH:MM":
        "diting notify quiet-hours：需要传入 off 或 HH:MM-HH:MM 时段",
    "diting notify quiet-hours: invalid HH:MM-HH:MM range":
        "diting notify quiet-hours：无效的 HH:MM-HH:MM 时间范围",
    "diting notify snooze: expected duration (e.g. 1h, 8h, 24h, off)":
        "diting notify snooze：需要提供暂停时长（例如 1h、8h、24h、off）",
    "diting notify snooze: invalid duration {val!r}":
        "diting notify snooze：无效的时长 {val!r}",
    "diting notify {sub}: expected on or off":
        "diting notify {sub}：需要传入 on 或 off",
    # ---- human-notifications-and-place-breadcrumbs ----
    "Internet connection": "外网连接",
    "Home router": "家里路由器",
    "Current Wi-Fi": "当前 Wi-Fi",
    "Local network service": "局域网服务",
    "Smart TV": "智能电视",
    "Smart device": "智能设备",
    "Storage": "网络存储",
    "Unidentified device (private address)": "未识别设备（开启了随机隐私地址）",
    "Unidentified Wi-Fi device": "未识别 Wi-Fi 设备",
    "Unidentified Bluetooth device": "未识别蓝牙设备",
    "New device on home Wi-Fi": "家里 Wi-Fi 接入了新设备",
    "New devices nearby": "附近同时出现多台新设备",
    "Tap to verify or mark as a trusted household device.":
        "点击查看设备信息，若是自家设备可标记为熟识。",
    "Internet connection lag": "外网连接出现卡顿",
    "Home router lag": "家里路由器响应变慢",
    "Internet packet loss": "外网连接出现丢包",
    "Home router packet loss": "家里路由器连接丢包",
    "Security alert": "无线与网络安全提醒",
    "Network health notice": "网络稳定性提醒",
    "Wireless signal change": "无线环境信号波动",
    "Wireless signal change ({mag} dB)": "当前 Wi-Fi 信号明显波动（{mag} dB）",
    "Wireless signal change near {loc}": "{loc} 附近无线信号波动",
    "Switched Wi-Fi access point on {ssid}": "{ssid} 已切换至信号更佳的节点",
    "Switched Wi-Fi access point": "Wi-Fi 已切换至新信号节点",
    "Switched Wi-Fi network to {ssid}": "已切换至 Wi-Fi「{ssid}」",
    "Wi-Fi network changed": "当前连接的网络已切换",
    "Wi-Fi address refreshed for {name}": "{name} 更新了局域网地址",
    "Unencrypted (Open)": "无密码开放网络",
    "Possible impersonating Wi-Fi ({ssid}): router changed from {known} to {vendor}":
        "发现疑似仿冒的同名 Wi-Fi（{ssid}）：设备厂商由 {known} 变为 {vendor}",
    "Possible impersonating Wi-Fi ({ssid}) on {vendor} hardware":
        "发现疑似仿冒的同名 Wi-Fi（{ssid}，来自 {vendor} 设备）",
    "Wi-Fi forced off {n} times rapidly (possible signal interference)":
        "Wi-Fi 短时间内异常断开 {n} 次（可能存在无线干扰或信号逼退）",
    "Following alert: {device} stayed with you across {n} places":
        "随行提醒：{device} 已跨 {n} 个地点持续出现在你附近",
    "A device has stayed with you across {n} places":
        "有设备已跨 {n} 个地点持续出现在你附近",
    "Wi-Fi protection weakened on {ssid}: {was} → {now}":
        "Wi-Fi 加密保护降级（{ssid}）：由 {was} 变为 {now}",
    "Brief lag spikes without packet loss (likely network congestion)":
        "网络偶发卡顿但未丢包（可能受大流量下载或信道拥挤影响）",
    "Router switched Wi-Fi bands {n} times automatically":
        "路由器自动切换了 {n} 次 2.4G/5G 频段",
    "Packet loss spike observed on {target}": "{target}出现短暂丢包波动",
    "Places: {trail}": "途经地点：{trail}",
}
