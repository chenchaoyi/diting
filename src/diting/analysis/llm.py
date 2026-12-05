"""LLM analyst prompt and combined Markdown bundle generation."""

from __future__ import annotations

from .. import i18n
from ..i18n import t
from .anonymize import Anonymizer
from .models import Report
from .render import render_markdown

def scene_llm_context_paragraph(report: Report) -> str:
    """Build the `[Scene context]` paragraph injected at the top of
    the LLM prompt.

    For single-scene captures the paragraph names the scene + cites
    the `llm_prior` from `scene_defaults`, backfilled with observed
    counters (BSSID / BLE identifiers) when available.

    For multi-scene mixes the paragraph names the mix and tells the
    LLM to compare across rather than apply one prior.

    For pre-scene-aware captures (no session_meta) the paragraph
    notes the gap and falls back to a generic prior.
    """
    from .. import scene as _scene_mod
    zh = i18n.get_lang() == i18n.ZH
    header = "[场景背景]" if zh else "[Scene context]"
    if not report.scenes:
        if zh:
            return (
                f"{header}\n"
                "场景未知（pre-scene-aware 抓取 —— JSONL 没有 "
                "session_meta 行）。只应用通用先验。数据可能属于以下"
                "任一：home（稀疏，新奇性重要）、office（密集企业基线"
                "流动）、public（充满敌意的共享 Wi-Fi）、audit（原始"
                "抓取，无过滤）。"
            )
        return (
            "[Scene context]\n"
            "Scene unknown (pre-scene-aware capture — JSONL has no "
            "session_meta line). Apply general priors only. The "
            "data may span any of: home (sparse, novelty matters), "
            "office (dense enterprise baseline churn), public "
            "(hostile shared Wi-Fi), or audit (raw capture, no "
            "filtering)."
        )
    counts: dict[str, int] = {}
    for s in report.scenes:
        counts[s] = counts.get(s, 0) + 1
    if len(counts) == 1:
        scene = next(iter(counts))
        try:
            prior = _scene_mod.scene_defaults(scene).get("llm_prior", "")
        except ValueError:
            prior = ""
        if prior:
            prior = t(prior)  # localized via the ZH catalog
        env_facts: list[str] = []
        if report.observed_bssid_count:
            env_facts.append(
                (f"观察到 BSSID 数 {report.observed_bssid_count}" if zh
                 else f"observed BSSID count {report.observed_bssid_count}")
            )
        if report.observed_ble_identifier_count:
            env_facts.append(
                (f"观察到 BLE 标识数 {report.observed_ble_identifier_count}"
                 if zh else
                 f"observed BLE identifier count "
                 f"{report.observed_ble_identifier_count}")
            )
        facts = (
            (f"（{'；'.join(env_facts)}）" if zh else
             f" ({'; '.join(env_facts)})") if env_facts else ""
        )
        rhythm = ""
        rh = report.hourly_rhythms.get("ble_device_seen")
        if rh is not None and rh.total >= 50:
            rhythm = (
                (f" 观察到的 BLE 到达节律：最忙约 {rh.peak_hour:02d}:00，"
                 f"最闲约 {rh.quiet_hour:02d}:00。") if zh else
                (f" Observed BLE-arrival rhythm: busiest around "
                 f"{rh.peak_hour:02d}:00, quietest around "
                 f"{rh.quiet_hour:02d}:00.")
            )
        if zh:
            return (
                f"{header}\n"
                f"这些会话在 `{scene}` 模式下抓取{facts}。{prior} "
                f"关注偏离这个基线的地方，而不是基线本身。{rhythm}"
            )
        return (
            f"[Scene context]\n"
            f"These sessions were captured in `{scene}` mode{facts}. "
            f"{prior} Look for departures from this baseline, not "
            f"the baseline itself.{rhythm}"
        )
    # Multi-scene
    parts = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    mix = ", ".join(f"{n} × `{name}`" for name, n in parts)
    if zh:
        return (
            f"{header}\n"
            f"输入跨多个场景：{mix}。把每个场景的先验应用到它自己的"
            f"子集，而不是平均。当同一指标在不同基线下讲出不同故事时，"
            f"跨场景对比。"
        )
    return (
        f"[Scene context]\n"
        f"Input spans multiple scenes: {mix}. Apply each scene's "
        f"prior to its own subset rather than averaging. Compare "
        f"across scenes where the same metric tells different "
        f"stories under different baselines."
    )


def build_llm_prompt(report: Report, *, raw_attached: bool = False) -> str:
    """Compose the analyst prompt.

    Substitutes the analyzed span / file count from the report context.
    When ``raw_attached`` is set (the `--raw` flow), adds a line telling
    the model a raw JSONL event log is attached alongside the briefing.
    """
    if report.span_start and report.span_end:
        span_str = (
            f"{report.span_start.date().isoformat()} → "
            f"{report.span_end.date().isoformat()}"
        )
    else:
        span_str = "an unknown span" if i18n.get_lang() != i18n.ZH \
            else "一段未知的时间"
    files = len(report.source_paths) or 1
    scene_para = scene_llm_context_paragraph(report)
    if i18n.get_lang() == i18n.ZH:
        return (
            f"{scene_para}\n\n"
            f"你是一名无线 / 网络分析师，正在审阅一份 `diting` 报告"
            f"（macOS 终端 Wi-Fi / BLE / LAN 监视器）。报告覆盖 "
            f"{span_str}，跨 {files} 个会话日志。\n\n"
            f"你的任务：\n\n"
            f"1. 找出数据支持的前 3 个模式。\n"
            f"2. 对每个模式，给出最可能的根因，以及报告中支持它的证据。\n"
            f"3. 建议用户可以用 diting 跑的具体后续调查（例如「周二 "
            f"14:00-15:00 用 --log 抓一段再分析」）。\n"
            f"4. 当报告里的 ASCII 图暗示某种趋势时，把趋势复述为一句话"
            f"的论断，并标注以下之一：「数据支持」「弱信号」「推测」。\n"
            f"5. 如果报告含匿名化附录，不要尝试解码句柄 —— 把句柄当作"
            f"不透明标识符来分析。\n\n"
            f"时序与人口视角 —— 请显式应用：\n"
            f"- 节律与聚集：每种信号（BLE 到达、丢包、延迟、扰动、漫游）"
            f"在一天里集中在什么时候？指出峰值 / 谷值窗口和任何爬升"
            f"（例如早高峰填充），并说明这个时间意味着什么（占用、拥塞"
            f"窗口、备份任务）。\n"
            f"- 按稳定身份的复现：区分「少数物理设备整天在场」和「大量"
            f"短暂过客」。注意：BLE MAC / 每次出现的 id 会轮换，按原始 "
            f"id 计数会高估 —— 请从报告里按稳定身份的人口数推理，而不是"
            f"出现次数。\n"
            f"- 停留：短暂（秒级）vs 常驻（小时级）—— 高短暂占比意味着"
            f"人流，而非固定设备群。\n"
            f"- 跨信号共现：丢包 / 延迟 / 扰动是否和 BLE 到达峰值集中在"
            f"相同的小时？如果是，给出假设（例如人到达带来的空口争用）"
            f"以及能验证它的抓取 —— 不要断言因果。\n"
            f"- off-hours 异常：在本应安静的时段（公司夜间、家里工作日）"
            f"出现的活动，比同样的活动出现在正常时段更值得注意 —— 点"
            f"出来，并说明可能是什么在活动。\n"
            f"- 读「监听覆盖」一节：活跃监听下的 0 事件意味着「监听了但"
            f"安静」（是一个结论），不是「未知」—— 不要说你无法评估一个"
            f"明明被监听的信号；把它当作健康/稳定的证据。\n\n"
            + (
                "随附了一份原始 JSONL 事件日志（与本简报一起附上）。用它来"
                "核对摘要、并深入摘要没有覆盖的细节（精确时间戳、RSSI 序列、"
                "事件顺序）—— 但人口计数请以简报里按稳定身份的数字为准，"
                "因为原始 id 会高估。\n\n" if raw_attached else ""
            ) +
            "输出格式：markdown。不要逐字重复报告数据 —— 要解读它。"
            "结论先行，再给证据。任何超出数据所示的推断都标为「假设」。\n\n"
            "重要：不要臆测数据没有触及的原因。如果某处看着可疑但你"
            "无法指向报告里具体的事件，就直说。\n\n"
            "请用中文输出你的分析。\n"
        )
    return (
        f"{scene_para}\n\n"
        f"You are a wireless / network analyst reviewing a "
        f"`diting` report (macOS terminal Wi-Fi / BLE / LAN "
        f"monitor). The report covers {span_str} across {files} "
        f"session log(s).\n\n"
        f"Your task:\n\n"
        f"1. Identify the top 3 patterns the data supports.\n"
        f"2. For each pattern, name the most likely root cause "
        f"and the evidence in the report that supports it.\n"
        f"3. Suggest concrete follow-up investigations the user "
        f"could run with diting (e.g. \"capture during Tuesday "
        f"14:00-15:00 with --log and re-analyze\").\n"
        f"4. Where ASCII charts in the report suggest a trend, "
        f"restate the trend as a one-line claim and tag it with "
        f"one of: \"supported by data\", \"weak signal\", "
        f"\"speculative\".\n"
        f"5. If the report includes an Anonymization appendix, "
        f"do NOT try to decode the handles — analyze using the "
        f"handles as opaque identifiers.\n\n"
        f"Temporal & population lenses — apply these explicitly:\n"
        f"- Rhythm & clustering: when does each signal concentrate "
        f"(BLE arrivals, loss, latency, stir, roams) by hour? Name "
        f"the peak / quiet windows and any ramp (e.g. a morning "
        f"fill-up), and say what the timing implies (occupancy, a "
        f"congestion window, a backup job).\n"
        f"- Recurrence by STABLE identity: distinguish a few physical "
        f"devices present all day from many brief pass-bys. CAUTION: "
        f"BLE MAC / per-sighting ids rotate, so counting raw ids "
        f"over-counts — reason from the report's stable-identity "
        f"population figures, not sighting counts.\n"
        f"- Dwell: transient (seconds) vs resident (hours) — high "
        f"transient share means foot-traffic, not a fixed population.\n"
        f"- Cross-signal coincidence: do loss / latency / stir cluster "
        f"in the same hours as the BLE-arrival peak? If so, state the "
        f"hypothesis (e.g. airtime contention as people arrive) and "
        f"the capture that would test it — do not assert cause.\n"
        f"- Off-hours anomalies: activity when the scene expects quiet "
        f"(office overnight, home workday) is more noteworthy than the "
        f"same activity in-hours — call it out and say what could be "
        f"active.\n"
        f"- Read the 'Monitoring coverage' section: zero events under an "
        f"ACTIVE monitor means 'monitored and quiet' (a finding), not "
        f"'unknown' — don't claim you can't assess a signal that was "
        f"monitored; treat it as evidence of a healthy / stable state.\n\n"
        + (
            "A raw JSONL event log is attached alongside this briefing. "
            "Use it to verify the summary and to investigate specifics the "
            "summary doesn't cover (exact timestamps, RSSI sequences, event "
            "ordering) — but trust the briefing's stable-identity figures for "
            "population counts, since raw ids over-count.\n\n"
            if raw_attached else ""
        ) +
        "Output format: markdown. Don't repeat the report data "
        "verbatim — interpret it. Lead with conclusions, then "
        "evidence. Mark any inference beyond what the data "
        "shows as \"hypothesis\".\n\n"
        "Important: don't speculate about causes the data "
        "doesn't touch. If something looks suspicious but you "
        "can't point to specific events in the report, say so.\n"
    )


def build_llm_document(
    report: Report,
    *,
    anonymizer: "Anonymizer | None" = None,
    raw_attached: bool = False,
) -> str:
    """One self-contained Markdown document for `--for-llm`: the analyst
    prompt, a horizontal rule, then the full Markdown report inline.

    Handing this single string to an LLM (paste or attach) gives it both
    the instructions and the data — no second file to copy. When
    `anonymizer` is non-None, the report half is anonymized; the prompt
    half carries no identifiers. When `raw_attached` is set, the prompt
    tells the model a raw JSONL log accompanies the briefing.
    """
    prompt = build_llm_prompt(report, raw_attached=raw_attached)
    body = render_markdown(report, anonymizer=anonymizer)
    return f"{prompt}\n\n---\n\n{body}"

