"""``diting report`` CLI subcommand — 7x24 network stability & device digest."""

from __future__ import annotations

import json
import math
import sys

from ..i18n import t
from ..weekly_report import (
    build_weekly_report,
    render_weekly_report_markdown,
    render_weekly_report_text,
)
from . import registry as _registry


def _run_report(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("report"), end="")
        return

    json_mode = "--json" in rest
    md_mode = "--markdown" in rest
    rest = [a for a in rest if a not in ("--json", "--markdown")]

    if json_mode and md_mode:
        _registry._emit_cli_error(
            t("diting report: --json and --markdown cannot be combined"),
            json_mode=True,
            code=2,
        )
        sys.exit(2)

    days_present, days_raw = _registry._pop_arg_value(rest, "--days")
    days = 7.0
    if days_present:
        if days_raw is None:
            _registry._emit_cli_error(
                t("diting report: --days requires a positive number"),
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
                    "diting report: --days must be a finite number in (0, 36500], got {val!r}",
                    val=days_raw,
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    if rest:
        _registry._emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="report", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    report = build_weekly_report(days=days)
    if json_mode:
        print(json.dumps(report, ensure_ascii=False))
        return
    if md_mode:
        print(render_weekly_report_markdown(report))
        return
    print(render_weekly_report_text(report))
