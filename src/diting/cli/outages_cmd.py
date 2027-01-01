"""``diting outages`` CLI subcommand — inspect recorded connectivity outages."""

from __future__ import annotations

import json
import math
import sys

from ..i18n import t
from ..outage_log import OutageStore, summarize_outages
from . import registry as _registry


def _run_outages(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("outages"), end="")
        return
    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    raw_mode = "--raw" in rest
    rest = [a for a in rest if a != "--raw"]

    days_present, days_raw = _registry._pop_arg_value(rest, "--days")
    days = 7.0
    if days_present:
        if days_raw is None:
            _registry._emit_cli_error(
                t("diting outages: --days requires a positive number"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            days = float(days_raw)
        except ValueError:
            days = -1.0
        if not math.isfinite(days) or days <= 0 or days > 36500:
            _registry._emit_cli_error(
                t(
                    "diting outages: --days must be a finite number in (0, 36500], got {val!r}",
                    val=days_raw,
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    if rest:
        _registry._emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="outages", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    from ..weekly_report import _split_isolated_router_artifacts

    store = OutageStore()
    raw_records = store.read_recent(days=days)
    if raw_mode:
        records = raw_records
        suppressed = 0
    else:
        records, filtered_windows = _split_isolated_router_artifacts(raw_records)
        suppressed = len(filtered_windows)
    summary = summarize_outages(records, days=days)
    summary["raw_count"] = len(raw_records)
    summary["isolated_artifacts_suppressed"] = suppressed

    if json_mode:
        print(json.dumps(summary, ensure_ascii=False))
        return

    print(
        t(
            "Outages (last {days:g}d): {n} · downtime {down:.1f}s · uptime {up:.2f}%",
            days=days,
            n=summary["count"],
            down=summary["total_downtime_s"],
            up=summary["uptime_pct"],
        )
    )
    if not records:
        print("  " + t("(no outages recorded)"))
        return
    for r in records:
        ssid_part = f" · {r.ssid}" if r.ssid else ""
        target_label = t(r.target)
        cause_label = t(r.cause)
        print(
            f"  {r.started_at}  {target_label:<6}  {r.duration_s:>6.1f}s  "
            f"{cause_label:<13}  {r.peak_loss_pct:.0f}%{ssid_part}"
        )
