"""Offline log analysis CLI subcommand (``diting analyze``)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from ..i18n import t
from .registry import _emit_cli_error, _render_help

# ---------- analyze (rule-based JSONL log reader) ----------

def _copy_to_clipboard(text: str) -> bool:
    """Put ``text`` on the macOS clipboard via ``pbcopy``. Returns True on
    success. Best-effort: if pbcopy is missing or fails (non-macOS, no GUI
    session), degrade silently — the written file is the fallback. Patched
    in tests so they never touch the real clipboard."""
    try:
        proc = subprocess.run(
            ["pbcopy"], input=text.encode("utf-8"),
            check=True, capture_output=True, timeout=5,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _run_analyze(args: list[str]) -> None:
    """Read JSONL log(s) and print rule-based insights.

    Accepts one or more paths (shell globs expand before this
    function sees them). With no path arg, picks the newest
    ``diting-*.jsonl`` in the current directory — convenient for
    "I just ran diting here, tell me what happened" without having
    to remember the timestamped filename.

    Optional `--since DURATION` (e.g. `--since 7d` / `--since 24h` /
    `--since 90m`) filters the merged event stream to events whose
    timestamp falls within the last DURATION before "now".
    """
    from .. import analyze

    if "--help" in args or "-h" in args:
        print(_render_help("analyze"), end="")
        return
    paths: list[Path] = []
    since: timedelta | None = None
    for_llm: bool = False
    for_llm_outdir: Path | None = None
    anonymize: bool = False
    raw: bool = False
    json_mode: bool = "--json" in args
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            json_mode = True
            i += 1
            continue
        if a == "--since":
            if i + 1 >= len(args):
                _emit_cli_error(
                    t(
                        "diting analyze: --since requires a duration "
                        "argument (e.g. --since 7d)",
                    ),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            try:
                since = analyze.parse_since(args[i + 1])
            except ValueError as exc:
                _emit_cli_error(
                    t(
                        "diting analyze: invalid --since value: {exc}",
                        exc=str(exc),
                    ),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            i += 2
            continue
        if a.startswith("--since="):
            try:
                since = analyze.parse_since(a.split("=", 1)[1])
            except ValueError as exc:
                _emit_cli_error(
                    t(
                        "diting analyze: invalid --since value: {exc}",
                        exc=str(exc),
                    ),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            i += 1
            continue
        if a == "--for-llm":
            # Boolean only — the out-dir lives in -o / --out-dir, so a
            # bare `--for-llm <log>` no longer swallows the input log
            # (the old footgun: it became the out-dir and mkdir crashed).
            for_llm = True
            i += 1
            continue
        if a.startswith("--for-llm="):  # back-compat: --for-llm=DIR
            for_llm = True
            for_llm_outdir = Path(a.split("=", 1)[1]).expanduser()
            i += 1
            continue
        if a in ("-o", "--out-dir"):
            if i + 1 >= len(args):
                _emit_cli_error(
                    t(
                        "diting analyze: {flag} requires a path argument",
                        flag=a,
                    ),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)
            for_llm_outdir = Path(args[i + 1]).expanduser()
            for_llm = True  # giving an output path means "write the file"
            i += 2
            continue
        if a.startswith("--out-dir="):
            for_llm_outdir = Path(a.split("=", 1)[1]).expanduser()
            for_llm = True
            i += 1
            continue
        if a == "--anonymize":
            anonymize = True
            i += 1
            continue
        if a == "--raw":
            raw = True
            for_llm = True  # --raw only makes sense with the briefing
            i += 1
            continue
        if a.startswith("-"):
            _emit_cli_error(
                t("diting analyze: unknown flag {flag!r}", flag=a),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        paths.append(Path(a).expanduser())
        i += 1

    if not paths:
        candidates = sorted(
            Path(".").glob("diting-*.jsonl"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0,
            reverse=True,
        )
        if candidates:
            paths = [candidates[0]]
        else:
            from .. import daemon as _daemon

            daemon_log = _daemon.daemon_logs_dir() / "daemon-events.jsonl"
            if daemon_log.is_file():
                paths = [daemon_log]
            else:
                _emit_cli_error(
                    t(
                        "diting analyze: no log file given and no "
                        "diting-*.jsonl found in the current directory.\n"
                        "Pass a path: diting analyze ~/wifi-20260507.jsonl",
                    ),
                    json_mode=json_mode,
                    code=2,
                )
                sys.exit(2)

    missing = [p for p in paths if not p.is_file()]
    if missing:
        if json_mode:
            _emit_cli_error(
                t("diting analyze: file not found: {path}", path=str(missing[0])),
                json_mode=True,
                code=2,
            )
        else:
            for p in missing:
                print(
                    t("diting analyze: file not found: {path}", path=str(p)),
                    file=sys.stderr,
                )
        sys.exit(2)

    all_events: list[dict] = []
    for p in paths:
        all_events.extend(analyze.parse_jsonl(p))
    all_events = analyze.sort_events_by_epoch(all_events)

    if since is not None:
        all_events = analyze.filter_since(
            all_events, since, preserve_session_meta=True,
        )

    report = analyze.analyze(
        all_events,
        source_paths=[str(p) for p in paths],
        since=since,
    )

    # In --json mode the structured report is the stdout output; the LLM
    # bundle (if also requested) is still written, but its human summary
    # goes to stderr so stdout stays pure JSON. `chrome` is the stream
    # for any human prose.
    chrome = sys.stderr if json_mode else sys.stdout
    anonymizer = analyze.Anonymizer() if anonymize else None

    if for_llm:
        # One self-contained file (prompt + report) + clipboard by default,
        # so the workflow is: run → paste into any AI chat.
        ts = datetime.now().strftime("%Y-%m-%dT%H-%M-%S")
        default_name = f"diting-analysis-for-llm-{ts}.md"
        if for_llm_outdir is None:
            out_path = Path(default_name)
        elif for_llm_outdir.suffix == ".md":
            out_path = for_llm_outdir           # -o names the file
        elif for_llm_outdir.exists() and not for_llm_outdir.is_dir():
            # -o points at an existing non-.md file — ambiguous; don't
            # mkdir over it. (Use a .md suffix to name an output file.)
            _emit_cli_error(
                t(
                    "diting analyze: output path is not a directory: {path}",
                    path=str(for_llm_outdir),
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        else:
            out_path = for_llm_outdir / default_name  # -o names a directory
        if out_path.exists() and out_path.is_dir():
            _emit_cli_error(
                t(
                    "diting analyze: output path is a directory: {path}",
                    path=str(out_path),
                ),
                json_mode=json_mode,
                code=2,
            )
            sys.exit(2)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        doc = analyze.build_llm_document(
            report, anonymizer=anonymizer, raw_attached=raw,
        )
        out_path.write_text(doc)
        size_kb = out_path.stat().st_size / 1024.0
        # Skip clipboard under --json (an agent run shouldn't hijack the
        # human's clipboard). The mapping is never copied.
        copied = (not json_mode) and _copy_to_clipboard(doc)

        # --raw: the AI also gets the raw event log. Reference the user's
        # existing input file(s) — no rewrite — UNLESS --anonymize, where the
        # original carries real identifiers so we write a scrubbed copy that
        # reuses the briefing's handles (same anonymizer instance).
        raw_files: list[Path] = []
        if raw:
            if anonymizer is not None:
                raw_out = out_path.parent / f"diting-raw-anonymized-{ts}.jsonl"
                with raw_out.open("w") as fh:
                    for ev in all_events:
                        fh.write(json.dumps(
                            analyze.scrub_event(ev, anonymizer),
                            ensure_ascii=False,
                        ) + "\n")
                raw_files = [raw_out]
            else:
                raw_files = list(paths)

        print(t(
            "✓ wrote {path}  ({kb:.1f} KB{suffix})",
            path=str(out_path),
            kb=size_kb,
            suffix=t(", anonymized") if anonymize else "",
        ), file=chrome)
        if copied:
            print(t("✓ copied to clipboard"), file=chrome)
        print(file=chrome)
        print(t(
            "paste into any AI chat (it already has the prompt + the data):",
        ) if copied else t(
            "paste this file into any AI chat (it has the prompt + the data):",
        ), file=chrome)
        # Brand + URL lines are language-neutral — not run through t().
        print("  Claude    https://claude.ai", file=chrome)
        print("  ChatGPT   https://chat.openai.com", file=chrome)
        print("  DeepSeek  https://chat.deepseek.com", file=chrome)
        print("  Gemini    https://gemini.google.com", file=chrome)
        print("  Kimi      https://www.kimi.com", file=chrome)
        print(t("  … or any other capable chat — submit and read back."),
              file=chrome)
        if raw_files:
            print(file=chrome)
            print(t(
                "also attach the raw event log to the same chat "
                "(too big for the clipboard):",
            ), file=chrome)
            for rf in raw_files:
                kb = rf.stat().st_size / 1024.0
                print(f"  {rf}  ({kb:.0f} KB)", file=chrome)
        if anonymizer is not None:
            mapping = anonymizer.mapping()
            if mapping:
                print(file=chrome)
                print(t(
                    "anonymization mapping "
                    "(keep this private — do NOT paste):",
                ), file=chrome)
                for handle, original in mapping:
                    print(f"  {handle} ↔ {original}", file=chrome)
        else:
            print(file=chrome)
            print(t(
                "(if you're pasting into a public LLM and want to "
                "scrub identifiers, re-run with --anonymize)",
            ), file=chrome)
        if not json_mode:
            return

    if json_mode:
        import json as _json
        print(_json.dumps(
            analyze.report_to_dict(report, anonymizer=anonymizer),
            ensure_ascii=False,
        ))
        if anonymizer is not None and not for_llm:
            mapping = anonymizer.mapping()
            if mapping:
                print(file=sys.stderr)
                print(t(
                    "anonymization mapping "
                    "(keep this private — do NOT paste):",
                ), file=sys.stderr)
                for handle, original in mapping:
                    print(f"  {handle} ↔ {original}", file=sys.stderr)
        return

    print(analyze.render(report, anonymizer=anonymizer), end="")
    if anonymizer is not None:
        mapping = anonymizer.mapping()
        if mapping:
            print()
            print(t(
                "anonymization mapping "
                "(keep this private — do NOT paste):",
            ))
            for handle, original in mapping:
                print(f"  {handle} ↔ {original}")


