"""``diting history`` CLI subcommand — browse unified historical outages & events."""

from __future__ import annotations

import json
import math
import sys

from ..history_log import (
    VALID_HISTORY_CATEGORIES,
    query_history,
    render_history_markdown,
    render_history_text,
)
from ..i18n import t
from . import registry as _registry


def _run_history(args: list[str]) -> None:
    rest = list(args)
    if "--help" in rest or "-h" in rest:
        print(_registry._render_help("history"), end="")
        return

    json_mode = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    md_mode = "--markdown" in rest
    rest = [a for a in rest if a != "--markdown"]
    raw_mode = "--raw" in rest
    rest = [a for a in rest if a != "--raw"]
    verbose_mode = "--verbose" in rest
    rest = [a for a in rest if a != "--verbose"]

    since_present, since_raw = _registry._pop_arg_value(rest, "--since")
    since_s = 86400.0 * 7.0
    if since_present:
        if not since_raw:
            _registry._emit_cli_error(
                t("diting history: --since requires a duration (e.g. 24h, 7d, 30d)"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            since_s = _registry._parse_duration_seconds(since_raw)
        except ValueError:
            since_s = -1.0
        if not math.isfinite(since_s) or since_s <= 0 or since_s > 36500 * 86400:
            _registry._emit_cli_error(
                t(
                    "diting history: invalid --since {val!r} (expected e.g. 24h, 7d, 30d)",
                    val=since_raw,
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    cat_present, cat_raw = _registry._pop_arg_value(rest, "--category")
    category = "all"
    if cat_present:
        if not cat_raw or cat_raw.strip().lower() not in VALID_HISTORY_CATEGORIES:
            _registry._emit_cli_error(
                t(
                    "diting history: --category must be one of {choices}",
                    choices=", ".join(VALID_HISTORY_CATEGORIES),
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        category = cat_raw.strip().lower()

    search_present, search_raw = _registry._pop_arg_value(rest, "--search")
    if search_present and search_raw is None:
        _registry._emit_cli_error(
            t("diting history: --search requires a query string"),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    limit_present, limit_raw = _registry._pop_arg_value(rest, "--limit")
    limit = 100
    if limit_present:
        if limit_raw is None:
            _registry._emit_cli_error(
                t("diting history: --limit requires a positive integer"),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        try:
            limit = int(limit_raw)
        except ValueError:
            limit = -1
        if limit <= 0 or limit > 500:
            _registry._emit_cli_error(
                t("diting history: --limit must be in 1..500, got {val!r}", val=limit_raw),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)

    if rest:
        _registry._emit_cli_error(
            t("diting {cmd}: unknown option {opt!r}", cmd="history", opt=rest[0]),
            json_mode=json_mode,
            code=2,
        )
        sys.exit(2)

    result = query_history(
        since_s=since_s,
        category=category,
        search=search_raw,
        limit=limit,
        include_raw_outages=raw_mode,
        include_spikes=verbose_mode or raw_mode,
    )
    if json_mode:
        print(json.dumps(result, ensure_ascii=False))
        return
    if md_mode:
        print(render_history_markdown(result))
        return
    print(render_history_text(result))
